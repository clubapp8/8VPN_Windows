"""8 VPN for Windows and Linux - engine side.

    apps -> TUN (sing-box) -> SOCKS5 127.0.0.1:<port> -> Aether -> internet

Two modes:
  * VPN   - sing-box owns a TUN adapter (Wintun on Windows, /dev/net/tun on Linux) and routes the whole PC through
            Aether (needs admin on Windows; on Linux root or the cap_net_admin file capability on sing-box).
  * Proxy - only Aether runs; the system proxy (Windows registry, GNOME or KDE settings) is pointed at its HTTP port
            (no admin).

Optional: a share gateway (gateway.py) - one address + port (SOCKS5 and HTTP together) that carries the final
output of the connected mode for other devices.
"""
import ctypes
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import deque

from PyQt6.QtCore import QObject, pyqtSignal

from gateway import ShareGateway

APP_NAME = "8VPN"
VERSION = "8.10"
AETHER_CORE_VERSION = "v2.8.8"   # the Aether core (clubapp8/8_Aether) shown in Settings and About
TELEGRAM = "https://t.me/Clubapp8"

IS_WIN = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
NO_WINDOW = 0x08000000 if IS_WIN else 0   # CREATE_NO_WINDOW (Windows only)
EXE = ".exe" if IS_WIN else ""            # suffix of the core programs (aether.exe on Windows, aether on Linux)


# ----------------------------------------------------------------- paths
def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource(*parts) -> str:
    base = getattr(sys, "_MEIPASS", app_dir())
    return os.path.join(base, *parts)


def child_env() -> dict:
    """Environment for the core programs. A PyInstaller build on Linux points LD_LIBRARY_PATH at its own bundled
    libraries; the cores must not inherit that (they use the system ones)."""
    env = dict(os.environ)
    if IS_LINUX and getattr(sys, "frozen", False):
        orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if orig is not None:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


_c1 = os.path.join(app_dir(), "core")                                   # zip / installed layout
_c2 = os.path.join(getattr(sys, "_MEIPASS", app_dir()), "core")        # single-file portable build
CORE_DIR = _c1 if os.path.isdir(_c1) else _c2
def _data_base() -> str:
    if IS_WIN:
        return os.environ.get("APPDATA", os.path.expanduser("~"))
    if IS_LINUX:   # ~/.config/8VPN (XDG)
        return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.expanduser("~")


DATA_DIR = os.path.join(_data_base(), APP_NAME)
os.makedirs(DATA_DIR, exist_ok=True)
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
PROXY_BACKUP = os.path.join(DATA_DIR, "proxy_backup.json")

AETHER_EXE = os.path.join(CORE_DIR, "aether" + EXE)
FXCORE_EXE = os.path.join(CORE_DIR, "fxcore" + EXE)
FX_DATA_DIR = os.path.join(DATA_DIR, "firefox")      # fxcore data folder: %APPDATA%\\8VPN\\firefox (Windows), ~/.config/8VPN/firefox (Linux)
SINGBOX_EXE = os.path.join(CORE_DIR, "sing-box" + EXE)
WINTUN_DLL = os.path.join(CORE_DIR, "wintun.dll")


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
    "tor_bridges": "auto",       # auto | always | never | custom
    "tor_custom_bridges": "",    # your own bridge lines, one per line (obfs4 / webtunnel / plain)
    "carrier": "h2",             # MASQUE transport: h2 | h3
    "sni_mode": "auto",          # MASQUE server name: auto (core picks the best) | base (www.cloudflare.com) | custom
    "sni_list": "chatgpt.com",   # custom mode: any number of names, one per line (or comma separated)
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
    # Firefox VPN (Mozilla's servers; own core: fxcore.exe)
    "fx_mode": "auto",           # auto (Mozilla's recommended server) | fast (lowest delay) | pick (a country)
    "fx_country": "",            # country code, used when fx_mode is "pick"
    "fx_transport": "h2",        # h2 (HTTP/2) | h3 (HTTP/3, QUIC)
    "fx_ip_version": "auto",     # IP version used to reach Mozilla: auto | ipv4 | ipv6
    "fx_fallback": True,         # Firefox alone cannot reach Mozilla: try again through Aether
    "fx_ping_fails": 5,          # Firefox routes: failed probes in a row before the link counts as dead
    "fx_alert_percent": 90,      # alert when an account used this share of its data (0 = alerts off)
    "schema": 0,
}
SCHEMA = 7

PROTOCOLS = [
    ("wg", "WireGuard"),
    ("masque", "MASQUE"),
    ("gool", "WARP-in-MASQUE (Gool)"),
    ("gool_classic", "WARP-in-WARP (Gool classic)"),
    ("mim", "MASQUE-in-MASQUE"),
]


TOR_PORT, PSIPHON_PORT = 1820, 1821
AETHER_FX_PORT = 1823   # internal SOCKS5 port of Aether when it feeds the Firefox core (Aether -> Firefox); loopback only


class Route:
    def __init__(self, name, family, psiphon, tor, no_warp, reverse, label, uses_firefox=0):
        self.name, self.family, self.psiphon, self.tor = name, family, psiphon, tor
        self.no_warp, self.reverse, self.label = no_warp, reverse, label
        self.uses_firefox = uses_firefox

    @property
    def usesFirefox(self):          # same name as the Android Route.usesFirefox
        return bool(self.uses_firefox)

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
    # Firefox VPN: its own core, never chained with Psiphon / Tor. "aether_firefox" = Aether feeds fxcore (-upstream).
    Route("firefox", "firefox", 0, 0, 1, 0, "Firefox VPN", 1),
    Route("aether_firefox", "aether", 0, 0, 0, 0, "Aether → Firefox", 1),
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
    return s.socks_port      # firefox / aether_firefox: fxcore's own SOCKS5 listens on socks_port (the exit)


def uses_firefox(s) -> bool:
    return route_of(s).uses_firefox == 1


def fx_country_arg(s) -> str:
    """What fxcore's -country flag gets: "" = recommended, "fastest", or a 2-letter country code."""
    if s.fx_mode == "fast":
        return "fastest"
    if s.fx_mode == "pick":
        c = (s.fx_country or "").strip().upper()
        return c if len(c) == 2 and c.isalpha() else ""
    return ""


def inner_ports(s) -> set:
    """Extra internal loopback ports the route needs besides socks_port / exit_port (Aether feeding fxcore;
    also Firefox alone when fx_fallback may start Aether)."""
    r = route_of(s)
    if r.name == "aether_firefox" or (r.name == "firefox" and s.fx_fallback):
        return {AETHER_FX_PORT}
    return set()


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
          5: mixed stays the TUN stack (system TCP + gVisor UDP: the fastest one on Windows)
          6: Firefox VPN settings (fx_*) appear; nothing is reset, missing keys already hold their defaults
          7: the MASQUE server name (SNI) goes to auto on every install and update, whatever it was before
             (custom or base); the custom list text is kept"""
        d = self.d
        old = d.get("schema", 0)
        if old < SCHEMA:
            if old < 3:
                for k in ("protocol", "carrier", "quick_reconnect", "fresh_after_drop", "max_tries",
                          "retry_delay_ms", "ping_fails", "ping_interval"):
                    d[k] = DEFAULTS[k]
            if old < 5:
                d["tun_stack"] = DEFAULTS["tun_stack"]
            if old < 7:
                d["sni_mode"] = DEFAULTS["sni_mode"]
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
        if not (1024 <= d["socks_port"] <= 65535) or d["socks_port"] in (TOR_PORT, PSIPHON_PORT):
            d["socks_port"] = 1819
        if d["route"] not in ROUTES:
            d["route"] = "aether"
        if not (1024 <= d["http_port"] <= 65535) or d["http_port"] in (d["socks_port"], TOR_PORT, PSIPHON_PORT):
            d["http_port"] = 1822 if d["socks_port"] != 1822 else 1823
        for k in ("max_tries", "ping_fails", "ping_interval", "mtu", "retry_delay_ms"):
            if not isinstance(d[k], int):
                d[k] = DEFAULTS[k]
        if d["split_mode"] not in ("off", "include", "exclude"):
            d["split_mode"] = "off"
        if d["tun_stack"] not in ("mixed", "system", "gvisor"):
            d["tun_stack"] = DEFAULTS["tun_stack"]
        if d["fx_mode"] not in ("auto", "fast", "pick"):
            d["fx_mode"] = DEFAULTS["fx_mode"]
        if d["fx_transport"] not in ("h2", "h3"):
            d["fx_transport"] = DEFAULTS["fx_transport"]
        if d["fx_ip_version"] not in ("auto", "ipv4", "ipv6"):
            d["fx_ip_version"] = DEFAULTS["fx_ip_version"]
        d["fx_country"] = d["fx_country"].strip().upper()[:2]
        if d["fx_mode"] == "pick" and len(d["fx_country"]) != 2:
            d["fx_mode"] = "auto"
        for k in ("fx_ping_fails", "fx_alert_percent"):
            if isinstance(d[k], bool) or not isinstance(d[k], int):
                d[k] = DEFAULTS[k]
        d["fx_ping_fails"] = max(1, min(20, d["fx_ping_fails"]))
        d["fx_alert_percent"] = max(0, min(100, d["fx_alert_percent"]))
        if d["tor_bridges"] not in ("auto", "always", "never", "custom"):
            d["tor_bridges"] = "auto"
        if d["sni_mode"] not in ("auto", "base", "custom"):
            d["sni_mode"] = DEFAULTS["sni_mode"]
        taken = (d["socks_port"], d["http_port"], TOR_PORT, PSIPHON_PORT)
        if not (1024 <= d["share_all_port"] <= 65535) or d["share_all_port"] in taken:
            d["share_all_port"] = next(p for p in (1830, 1831, 1832, 1833) if p not in taken)

    def tries(self): return max(1, min(999, self.max_tries))
    def retry_s(self): return max(0.1, min(60.0, self.retry_delay_ms / 1000))
    def ping_limit(self):
        n = self.fx_ping_fails if route_of(self).uses_firefox else self.ping_fails
        return max(1, min(20, n))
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
    if uses_firefox(s):   # fxcore has no HTTP listener (Android: !usesFirefox); the exit is SOCKS5 only
        return False
    return bool(s.http_enabled or s.http_share or (s.mode == "proxy" and s.system_proxy))


def local_of(bind: str) -> str:
    """Address this app uses to reach a listener that is bound to `bind`."""
    return "127.0.0.1" if bind in ("0.0.0.0", "") else bind


# ------------------------------------------------------------ WARP identity backup
# The WARP identity (aether*.toml) is created through api.cloudflareclient.com, which filtering often resets.
# Once one exists it is copied to a folder that "Clear cache" does not touch and restored when it is missing.
def _aether_dir(): return os.path.join(DATA_DIR, "aether")


def _clear_aether_sni_cache():
    """Forgets what the core saved for the old network: the last working gateway and the server name
    (SNI) that passed the test there (aether-lastconn*.toml and aether-sni*.toml in the core folder), so the
    next start scans and tests again instead of trusting a choice made on another network. The WARP
    identity, Psiphon and Tor data are not touched. The core never needs these files to exist."""
    try:
        for n in os.listdir(_aether_dir()):
            if n.startswith("aether-lastconn") or n.startswith("aether-sni"):
                try:
                    os.remove(os.path.join(_aether_dir(), n))
                except OSError:
                    pass
    except OSError:
        pass


def clear_cache_if_new_network(log=None):
    """A session that starts on another network than the previous one (new Wi-Fi, another router, cable
    after Wi-Fi) begins with that cache cleared. Same network: the cache stays, so a quick reconnect works."""
    try:
        sig = net_signature()
        if not sig:
            return
        sig = "|".join(sig)
        p = os.path.join(DATA_DIR, "net_state.json")
        try:
            with open(p, encoding="utf-8") as f:
                last = json.load(f).get("last")
        except (OSError, ValueError):
            last = None
        if last != sig:
            _clear_aether_sni_cache()
            if log:
                log("New network: saved gateway and server name cleared")
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"last": sig}, f)
    except Exception:
        pass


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


# ------------------------------------------------------------ custom Tor bridges
_TOR_SUPPORTED = ("obfs4", "webtunnel")   # the app ships lyrebird only


_SNI_SPLIT = re.compile(r"[,\n\r\t ;]+")


def _sni_clean(v: str) -> str:
    v = v.strip().lower()
    for pre in ("https://", "http://"):
        if v.startswith(pre):
            v = v[len(pre):]
    return v.split("/", 1)[0].rstrip(".")


def sni_valid(n: str) -> bool:
    """A domain name: labels of a-z, 0-9 and '-', at least two of them, and a last label with a letter (so no IPv4)."""
    if len(n) > 253 or "." not in n:
        return False
    labels = n.split(".")
    for l in labels:
        if not l or len(l) > 63 or l.startswith("-") or l.endswith("-") or not re.fullmatch(r"[a-z0-9-]+", l):
            return False
    return any(c.isalpha() for c in labels[-1])


def sni_names(text: str):
    """The user's text as clean, valid, unique names (lower case, no scheme or path)."""
    out = [_sni_clean(x) for x in _SNI_SPLIT.split(text or "")]
    return list(dict.fromkeys(x for x in out if x and sni_valid(x)))


def sni_invalid(text: str):
    """Entries of the text that are not usable names (an IP address, a typo, ...)."""
    out = [_sni_clean(x) for x in _SNI_SPLIT.split(text or "")]
    return list(dict.fromkeys(x for x in out if x and not sni_valid(x)))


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
    return t == "" or t in _TOR_SUPPORTED


def tor_file_text(text: str) -> str:
    """The file content in torrc shape (each line starts with "Bridge "), only usable lines."""
    return "\n".join("Bridge " + ln for ln in tor_lines(text) if tor_usable(ln))


# Set at the start of a session, so probes and sing-box talk to the address the core really bound.
LOCAL = {"host": "127.0.0.1"}


def lan_addresses():
    """IPv4 addresses other devices can use to reach this PC: [(adapter name, ip)]."""
    out = []
    try:
        import psutil
        up = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            if name in ("8VPN", "lo") or "loopback" in name.lower() or (name in up and not up[name].isup):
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
    elif IS_LINUX:
        try:
            out = subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True, timeout=15).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[3].rsplit(":", 1)[-1] == str(port):
                    pids.update(int(x) for x in re.findall(r"pid=(\d+)", line))
        except Exception:
            pass
    return pids


def _kill_pid(pid: int):
    """Linux: ends a process and everything it started."""
    try:
        import psutil
        p = psutil.Process(pid)
        victims = [p] + p.children(recursive=True)
        for v in victims:
            try:
                v.kill()
            except Exception:
                pass
        return
    except ImportError:
        pass
    except Exception:
        return   # already gone, or not ours to end
    try:
        os.kill(pid, 9)
    except OSError:
        pass


def free_port(port: int, log=print) -> bool:
    """Kill whatever listens on `port`. Returns True when the port is free afterwards."""
    if not port_open(port):
        return True
    me = os.getpid()
    for pid in listening_pids(port) - {0, 4, me}:
        log(f"port {port} is used by PID {pid}, closing it")
        try:
            if IS_WIN:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                               creationflags=NO_WINDOW, capture_output=True, timeout=15)
            else:
                _kill_pid(pid)
        except Exception as e:
            log(f"could not close PID {pid}: {e}")
    for _ in range(20):
        if not port_open(port):
            return True
        time.sleep(0.25)
    return False


CORE_PROCS = tuple(n + EXE for n in ("aether", "sing-box", "psiphon-tunnel-core", "lyrebird", "fxcore"))
HELPER_PROCS = tuple(n + EXE for n in ("aether", "psiphon-tunnel-core", "lyrebird", "fxcore"))   # everything except the TUN


def _is_core_proc(p, want) -> bool:
    """A running process that is one of our cores. On Linux the name is cut at 15 characters, and a program of
    the same name that does not live in our core folder (the user's own sing-box, say) is never touched."""
    name = (p.info.get("name") or "").lower()
    if name not in want and not (IS_LINUX and len(name) >= 15 and any(w.startswith(name) for w in want)):
        return False
    if IS_LINUX:
        try:
            return os.path.realpath(p.exe()).startswith(os.path.realpath(CORE_DIR) + os.sep)
        except Exception:
            return False
    return True


def kill_leftovers(log=print, names=CORE_PROCS):
    """Close cores left behind by a crashed or force-closed earlier session.
    Uses psutil (no helper process is started, so it takes milliseconds); taskkill is only the fallback."""
    want = {n.lower() for n in names}
    try:
        import psutil
        me = os.getpid()
        procs = []
        for p in psutil.process_iter(["name"]):
            if p.pid != me and _is_core_proc(p, want):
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
    """Windows: elevated. Linux: root, or sing-box carries the file capability that lets it create the TUN device."""
    if IS_LINUX:
        return os.geteuid() == 0 or has_tun_caps()
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


_CAP_NET_ADMIN = 12


def has_tun_caps(path: str = None) -> bool:
    """Linux: sing-box has cap_net_admin in its permitted + effective file capabilities (setcap ...+ep)."""
    try:
        data = os.getxattr(path or SINGBOX_EXE, "security.capability")
    except (OSError, AttributeError):
        return False
    if len(data) < 8:
        return False
    effective = int.from_bytes(data[0:4], "little") & 1
    permitted = int.from_bytes(data[4:8], "little")
    return bool(effective and permitted & (1 << _CAP_NET_ADMIN))


def grant_tun_permission(log=print) -> bool:
    """Linux: asks once (a polkit password dialog) to give sing-box the right to create the TUN adapter, so that
    the app itself keeps running as the normal user. The packages (.deb / install.sh) already do this."""
    if not IS_LINUX:
        return False
    if is_admin():
        return True
    if not os.path.isfile(SINGBOX_EXE):
        log("sing-box is missing")
        return False
    setcap = shutil.which("setcap") or next((x for x in ("/usr/sbin/setcap", "/sbin/setcap") if os.path.exists(x)), None)
    pkexec = shutil.which("pkexec")
    if not setcap or not pkexec:
        log("cannot ask for permission: setcap (libcap2-bin) or pkexec (polkit) is missing. Run once as root: "
            f"setcap cap_net_admin,cap_net_raw,cap_net_bind_service+ep {SINGBOX_EXE}")
        return False
    try:
        r = subprocess.run([pkexec, setcap, "cap_net_admin,cap_net_raw,cap_net_bind_service+ep", SINGBOX_EXE],
                           capture_output=True, text=True, timeout=180, env=child_env())
        if r.returncode != 0:
            log(f"setcap failed ({r.returncode}): {(r.stderr or r.stdout or '').strip()[:200]}")
    except Exception as e:
        log(f"setcap failed: {e}")
    return has_tun_caps()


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


# ------------------------------------------------ Linux system proxy (GNOME / KDE)
_NO_PROXY = ["localhost", "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1"]
_GS_KEYS = (("org.gnome.system.proxy", "mode"), ("org.gnome.system.proxy", "ignore-hosts"),
            ("org.gnome.system.proxy.http", "host"), ("org.gnome.system.proxy.http", "port"),
            ("org.gnome.system.proxy.https", "host"), ("org.gnome.system.proxy.https", "port"),
            ("org.gnome.system.proxy.socks", "host"), ("org.gnome.system.proxy.socks", "port"))
_KDE_KEYS = ("ProxyType", "httpProxy", "httpsProxy", "socksProxy", "NoProxyFor")


def _run_quiet(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=child_env())
    except Exception:
        return None


def _split_proxy(server: str):
    """'127.0.0.1:1822' -> ('http', '127.0.0.1', 1822); 'socks=127.0.0.1:1819' -> ('socks', '127.0.0.1', 1819)."""
    kind = "http"
    if server.startswith("socks="):
        kind, server = "socks", server[len("socks="):]
    host, _, port = server.rpartition(":")
    return kind, host or "127.0.0.1", int(port)


def _kde_tool(prefix: str):
    return shutil.which(prefix + "6") or shutil.which(prefix + "5")


def _linux_proxy_kind() -> str:
    """kde | gnome | '' (no desktop settings we can drive)."""
    desk = (os.environ.get("XDG_CURRENT_DESKTOP", "") + ":" + os.environ.get("DESKTOP_SESSION", "")).lower()
    if "kde" in desk or "plasma" in desk:
        if _kde_tool("kreadconfig") and _kde_tool("kwriteconfig"):
            return "kde"
    if shutil.which("gsettings"):
        r = _run_quiet(["gsettings", "get", "org.gnome.system.proxy", "mode"])
        if r is not None and r.returncode == 0:
            return "gnome"
    return ""


def _kde_get(key):
    r = _run_quiet([_kde_tool("kreadconfig"), "--file", "kioslaverc", "--group", "Proxy Settings", "--key", key])
    return (r.stdout.strip() if r is not None and r.returncode == 0 else "")


def _kde_set(key, value):
    _run_quiet([_kde_tool("kwriteconfig"), "--file", "kioslaverc", "--group", "Proxy Settings", "--key", key, str(value)])


def _kde_reload():
    if shutil.which("dbus-send"):
        _run_quiet(["dbus-send", "--session", "--type=signal", "/KIO/Scheduler",
                    "org.kde.KIO.Scheduler.reparseSlaveConfiguration", "string:"])


def _linux_set_proxy(server: str):
    kind = _linux_proxy_kind()
    if not kind:
        return
    pk, host, port = _split_proxy(server)
    if not os.path.exists(PROXY_BACKUP):   # remember what the user had (once)
        if kind == "gnome":
            vals = {}
            for sch, key in _GS_KEYS:
                r = _run_quiet(["gsettings", "get", sch, key])
                if r is not None and r.returncode == 0:
                    vals[f"{sch} {key}"] = r.stdout.strip()
            backup = {"kind": "gnome", "values": vals}
        else:
            backup = {"kind": "kde", "values": {k: _kde_get(k) for k in _KDE_KEYS}}
        with open(PROXY_BACKUP, "w") as f:
            json.dump(backup, f)
    if kind == "gnome":
        for kd in ("http", "https", "socks"):   # clear the others first, so a leftover never wins
            _run_quiet(["gsettings", "set", f"org.gnome.system.proxy.{kd}", "host", "''"])
            _run_quiet(["gsettings", "set", f"org.gnome.system.proxy.{kd}", "port", "0"])
        for kd in (("socks",) if pk == "socks" else ("http", "https")):
            _run_quiet(["gsettings", "set", f"org.gnome.system.proxy.{kd}", "host", f"'{host}'"])
            _run_quiet(["gsettings", "set", f"org.gnome.system.proxy.{kd}", "port", str(port)])
        _run_quiet(["gsettings", "set", "org.gnome.system.proxy", "ignore-hosts", str(_NO_PROXY)])
        _run_quiet(["gsettings", "set", "org.gnome.system.proxy", "mode", "'manual'"])
    else:
        http = f"http://{host}:{port}" if pk == "http" else ""
        socks = f"socks://{host}:{port}" if pk == "socks" else ""
        _kde_set("httpProxy", http)
        _kde_set("httpsProxy", http)
        _kde_set("socksProxy", socks)
        _kde_set("NoProxyFor", ",".join(_NO_PROXY))
        _kde_set("ProxyType", 1)
        _kde_reload()


def _linux_restore_proxy(b: dict):
    vals = b.get("values") or {}
    if b.get("kind") == "gnome" and shutil.which("gsettings"):
        mode = None
        for k, v in vals.items():
            sch, key = k.rsplit(" ", 1)
            if (sch, key) == ("org.gnome.system.proxy", "mode"):
                mode = v
                continue
            _run_quiet(["gsettings", "set", sch, key, v])
        if mode is not None:   # the mode goes last, after the addresses are back
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy", "mode", mode])
    elif b.get("kind") == "kde" and _kde_tool("kwriteconfig"):
        for k in _KDE_KEYS:
            if k != "ProxyType" and k in vals:
                _kde_set(k, vals[k])
        _kde_set("ProxyType", vals.get("ProxyType") or 0)
        _kde_reload()


def _desktop_quote(a: str) -> str:
    """One argument of an Exec= line (freedesktop Desktop Entry spec)."""
    if not re.search(r'[\s"\'\\><~|&;$*?#()`]', a):
        return a
    return '"' + re.sub(r'(["`$\\])', r"\\\1", a) + '"'


def _linux_autostart(on: bool):
    """Start with the desktop session: an XDG autostart entry (~/.config/autostart/8VPN.desktop)."""
    d = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "autostart")
    path = os.path.join(d, APP_NAME + ".desktop")
    if not on:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--minimized"]
    else:
        cmd = [sys.executable, os.path.abspath(sys.argv[0]), "--minimized"]
    os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=8 VPN\nComment=8 VPN\n"
                f"Exec={' '.join(_desktop_quote(c) for c in cmd)}\nIcon=8vpn\nTerminal=false\n"
                "X-GNOME-Autostart-enabled=true\n")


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
    if IS_LINUX:
        _linux_set_proxy(server)
        return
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
    if IS_LINUX:
        if os.path.exists(PROXY_BACKUP):
            try:
                with open(PROXY_BACKUP) as f:
                    b = json.load(f)
                _linux_restore_proxy(b)
            except Exception:
                pass
            try:
                os.remove(PROXY_BACKUP)
            except OSError:
                pass
        return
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
    programs listed in the Run key, so a Scheduled Task with the highest privileges is used.
    Linux: an XDG autostart entry."""
    if IS_LINUX:
        _linux_autostart(on)
        return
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
# Desktop builds are published in the Android repository's releases, next to the APK.
RELEASES_PAGE = "https://github.com/clubapp8/8vpn/releases"
RELEASES_API = "https://api.github.com/repos/clubapp8/8vpn/releases?per_page=30"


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


def pick_release(releases, kind):
    """Newest published release that has a desktop file of this kind: (tag, download url) or None.
    Android-only releases in the same repository are skipped. kind: setup | portable | linux."""
    suffix = {"setup": "setup.exe", "portable": "portable.exe", "linux": ".tar.gz"}[kind]
    best = None
    for rel in releases:
        if rel.get("draft") or rel.get("prerelease"):
            continue
        for a in rel.get("assets", []):
            n = a.get("name", "").lower()
            url = a.get("browser_download_url")
            if url and n.endswith(suffix) and (kind != "linux" or "linux" in n):
                if best is None or is_newer(rel["tag_name"], best[0]):
                    best = (rel["tag_name"], url)
                break
    return best


def check_update():
    """Looks for the newest desktop build. Returns (tag, newer, download url). Raises on failure."""
    import urllib.request
    req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                        "User-Agent": "8vpn-linux" if IS_LINUX else "8vpn-windows"})
    with urllib.request.urlopen(req, timeout=15) as r:
        releases = json.load(r)
    want = "portable" if CORE_DIR == _c2 else "setup"   # single-file build vs installed / zip build
    if IS_LINUX:
        want = "linux"
    found = pick_release(releases, want)
    if found is None:   # no desktop file published yet
        return VERSION, False, RELEASES_PAGE
    tag, url = found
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


def parse_default_route_linux(text: str):
    """Best (lowest metric) IPv4 default route from /proc/net/route, ignoring our own TUN.
    Returns (gateway, interface name) or None."""
    best = None
    for line in (text or "").splitlines()[1:]:
        f = line.split()
        if len(f) < 8 or f[1] != "00000000" or f[7] != "00000000" or f[0] == "8VPN":
            continue
        try:
            if not int(f[3], 16) & 1:   # RTF_UP
                continue
            metric = int(f[6])
            gw = socket.inet_ntoa(struct.pack("<L", int(f[2], 16)))
        except (ValueError, struct.error):
            continue
        if best is None or metric < best[0]:
            best = (metric, gw, f[0])
    return (best[1], best[2]) if best else None


def net_signature():
    """Identifies the physical default network (Wi-Fi / Ethernet / another router). None = offline."""
    if IS_LINUX:
        try:
            with open("/proc/net/route", encoding="ascii") as f:
                return parse_default_route_linux(f.read())
        except OSError:
            return None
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
    if http_on(s):
        a += ["--http-proxy", f"{http_bind(s)}:{s.http_port}"]

    a += {"aether_psiphon": ["--psiphon"], "psiphon_only": ["--psiphon-only"], "psiphon_reverse": ["--psiphon-reverse"],
          "aether_tor": ["--tor"], "tor_only": ["--tor-only"], "tor_reverse": ["--tor-reverse"]}.get(r.name, [])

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

        # Server name of the MASQUE ClientHello (MASQUE, and both hops of MASQUE-in-MASQUE).
        #   auto   : the core tests its own list and uses the best name that passes (no flag)
        #   base   : always www.cloudflare.com
        #   custom : one name is sent as it is; several names replace the list that auto chooses from
        if proto in ("masque", "mim"):
            if s.sni_mode == "base":
                a += ["--masque-sni", "base"]
            elif s.sni_mode == "custom":
                names = sni_names(s.sni_list)
                if len(names) == 1:
                    a += ["--masque-sni", names[0]]
                elif len(names) > 1:
                    a += ["--masque-sni", "auto", "--masque-sni-list", ",".join(names)]

        a += ["--scan", s.scan]
        if s.noize != "default":
            a += ["--noize", s.noize]
        a.append({"6": "-6", "dual": "--dual"}.get(s.ip_version, "-4"))
        a.append("--no-quick-reconnect" if (fresh or not s.quick_reconnect) else "--quick-reconnect")
        if s.dns.strip():
            a += ["--dns", csv(s.dns)]

    if s.route_block.strip():
        a += ["--route-block", csv(s.route_block)]
    if s.route_direct.strip():
        a += ["--route-direct", csv(s.route_direct)]
    if s.upstream.strip():
        a += ["--upstream", s.upstream.strip()]

    if r.psiphon:
        exe = _pt_bin("psiphon-tunnel-core" + EXE)
        if exe:
            a += ["--psiphon-bin", exe]
        a += ["--psiphon-dir", psiphon_dir(psi_slot)]
        if r.name != "psiphon_only":
            a += ["--psiphon-bind", f"{socks_bind(s)}:{PSIPHON_PORT}"]
        a += ["--psiphon-mode", s.psiphon_mode]
        if s.psiphon_region.strip():
            a += ["--psiphon-region", s.psiphon_region.strip().upper()]
    if r.tor:
        a += ["--tor-dir", os.path.join(DATA_DIR, "aether", "tor")]
        if r.name != "tor_only":
            a += ["--tor-bind", f"{socks_bind(s)}:{TOR_PORT}"]
        if s.tor_bridges == "always":
            a.append("--tor-bridges")
        elif s.tor_bridges == "never":
            a.append("--no-tor-bridges")
        elif s.tor_bridges == "custom":
            # The user's own bridge lines go to a file in torrc shape; empty or unusable text means automatic.
            txt = tor_file_text(s.tor_custom_bridges)
            if txt:
                try:
                    os.makedirs(os.path.join(DATA_DIR, "aether"), exist_ok=True)
                    f = os.path.join(DATA_DIR, "aether", "tor-bridges.txt")
                    with open(f, "w", encoding="utf-8") as fh:
                        fh.write(txt + "\n")
                    a += ["--tor-bridge-file", f]
                except OSError:
                    pass
    if s.perf != "auto":
        a += ["--perf", s.perf]
    a += split_args(s.extra_args)
    return a


def split_names(v: str):
    """Program names from the split-tunnel text (Windows: adds .exe when missing)."""
    out = []
    for x in re.split(r"[,\n;]+", v or ""):
        x = x.strip().strip('"')
        if not x:
            continue
        x = os.path.basename(x.replace("\\", "/"))
        out.append(x if not IS_WIN or x.lower().endswith(".exe") else x + ".exe")
    return list(dict.fromkeys(out))


FX_DOH_BY_IP = {"1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9", "149.112.112.112"}


def singbox_dns_server(s, dns: str) -> dict:
    """The resolver sing-box asks THROUGH the proxy (remote DNS). Aether / Psiphon / Tor carry any TCP port, so plain
    DNS over TCP works. Mozilla's proxy only connects to the web ports (80, 443, 8080, 8443), so for the Firefox routes
    the names are resolved over HTTPS (port 443) instead (SingBox.kt dnsServer). Resolvers that do not answer DoH on
    their IP address are replaced by Cloudflare."""
    if not uses_firefox(s):
        return {"type": "tcp", "tag": "remote", "server": dns, "detour": "proxy"}
    return {"type": "https", "tag": "remote", "server": dns if dns in FX_DOH_BY_IP else "1.1.1.1", "detour": "proxy"}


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
        {"process_path_regex": [("(?i)^" + re.escape(CORE_DIR) + r"\\.*") if IS_WIN else ("^" + re.escape(CORE_DIR) + "/.*")],
         "outbound": "direct"},
    ]
    apps = split_names(s.split_apps)
    if apps and s.split_mode == "exclude":
        rules.append({"process_name": apps, "outbound": "direct"})
    elif apps and s.split_mode == "include":
        rules.append({"process_name": apps, "invert": True, "outbound": "direct"})
    rules += [
        {"protocol": "dns", "action": "hijack-dns"},
        # Refuse QUIC so apps fall back to TCP at once instead of waiting on a slow UDP relay.
        {"network": "udp", "port": 443, "action": "reject"},
    ]
    if r.tor:
        rules.append({"network": "udp", "action": "reject"})  # Tor has no UDP at all
    rules.append({"ip_is_private": True, "outbound": "direct"})
    return {
        "log": {"level": "warn", "timestamp": True},
        "dns": {
            "servers": [singbox_dns_server(s, dns_server)],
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


# ------------------------------------------------------- Firefox VPN core (fxcore.exe)
FX_API_LIMIT = 4_000_000


class FxResp:
    """One answer of the fxcore private API."""

    def __init__(self, code: int, data: bytes):
        self.code, self.bytes = code, data

    @property
    def body(self) -> str:
        return self.bytes.decode("utf-8", "replace")

    @property
    def ok(self) -> bool:
        return 200 <= self.code <= 299

    def json(self):
        try:
            return json.loads(self.body)
        except Exception:
            return None

    def error_text(self) -> str:
        """The core's own words for a refused request ({"error": "..."}), or ""."""
        j = self.json()
        return str(j.get("error", "")) if isinstance(j, dict) else ""


class FxOp:
    """Outcome of a request that answers only "done" or a reason; error == "" when the core could not be reached."""

    def __init__(self, ok: bool, error: str = ""):
        self.ok, self.error = ok, error

    def __bool__(self):
        return self.ok


def _fx_op(r) -> FxOp:
    if r is None:
        return FxOp(False)
    return FxOp(True) if r.ok else FxOp(False, r.error_text())


class FxLocation:
    def __init__(self, code, name, city="", recommended=False, ping_ms=0, ping_error=""):
        self.code, self.name, self.city, self.recommended = code, name, city, recommended
        self.ping_ms, self.ping_error = ping_ms, ping_error


class FxAccountInfo:
    def __init__(self, id="", email="", status="", reason="", used_percent=0.0, active=False, unlimited=False,
                 limit_bytes=0, remaining_bytes=0, reset_date="", enabled=True, has_password=False):
        self.id, self.email, self.status, self.reason = id, email, status, reason
        self.used_percent, self.active, self.unlimited = used_percent, active, unlimited
        self.limit_bytes, self.remaining_bytes, self.reset_date = limit_bytes, remaining_bytes, reset_date
        self.enabled, self.has_password = enabled, has_password

    @property
    def needs_sign_in(self) -> bool:
        return "reauth" in (self.status or "").lower()

    def quota_text(self) -> str:
        return fx_quota_text(self.unlimited, self.limit_bytes, self.remaining_bytes, self.reset_date)


class FxSignIn:
    """One sign-in as the core reports it; step is working, need_*, done, failed or cancelled."""

    def __init__(self, id="", step="", message="", error="", error_code="", captcha=""):
        self.id, self.step, self.message = id, step, message
        self.error, self.error_code, self.captcha = error, error_code, captcha

    @property
    def finished(self) -> bool:
        return self.step in ("done", "failed", "cancelled")

    @property
    def waits_for_person(self) -> bool:
        return self.step.startswith("need_")


def _gb(b) -> str:
    return f"{b / 1073741824:.1f} GB"


def fx_quota_text(unlimited, limit, remaining, reset) -> str:
    """"12.3 GB / 50.0 GB · 2026-01-31", "Unlimited", or "" when Mozilla has not reported the data yet."""
    if unlimited:
        return "Unlimited"
    if limit <= 0:
        return ""
    return f"{_gb(max(0, remaining))} / {_gb(limit)}" + (f" · {reset}" if reset else "")


def _fx_sign_in_of(r) -> "FxSignIn | None":
    if r is None:
        return None
    o = r.json()
    if not isinstance(o, dict):
        return None
    if not r.ok:
        return FxSignIn("", "failed", "", str(o.get("error") or "error"), "", "")
    return FxSignIn(str(o.get("id", "")), str(o.get("step", "")), str(o.get("message", "")),
                    str(o.get("error", "")), str(o.get("error_code", "")), str(o.get("captcha", "")))


class FxBackupAccount:
    def __init__(self, email="", has_password=False, exists=False):
        self.email, self.has_password, self.exists = email, has_password, exists


class FxBackupPeek:
    """Which accounts a backup file holds (backup_inspect); ok False + error == "" means the core was unreachable."""

    def __init__(self, ok: bool, accounts=None, error: str = ""):
        self.ok, self.accounts, self.error = ok, accounts or [], error


class FxBackupDone:
    def __init__(self, ok: bool, added: int = 0, updated: int = 0, error: str = ""):
        self.ok, self.added, self.updated, self.error = ok, added, updated, error


def _qid(x) -> str:
    """An id as one URL path segment."""
    from urllib.parse import quote
    return quote(str(x), safe="")


class FirefoxCore:
    """Runs fxcore.exe (the Firefox VPN core) as a child process; port of FirefoxCore.kt.

    The core listens as a SOCKS5 proxy on <socks_bind>:<socks_port>. Its private API listens on a random
    loopback port (the FXCORE_READY line says which) and wants the token from <data-dir>/local-api.token
    in the X-Local-Token header. stdin must stay open: closing it is how the core is told to stop."""

    def __init__(self, data_dir: str = None, exe: str = None, log=print):
        self.data_dir = data_dir or FX_DATA_DIR
        self.exe = exe or FXCORE_EXE
        self.log = log
        self.proc = None
        self.addr = None          # "127.0.0.1:port" of the private API
        self.token = None
        self._lock = threading.Lock()

    # -------------------------------------------------------------- state
    @property
    def alive(self) -> bool:
        p = self.proc
        return p is not None and p.poll() is None

    @property
    def api_ready(self) -> bool:
        return self.addr is not None and self.token is not None

    # ------------------------------------------------------------- start
    def build_args(self, s, off: bool = False, upstream: str = None) -> list:
        a = [self.exe, "-data-dir", self.data_dir,
             "-listen", f"{socks_bind(s)}:{s.socks_port}",
             "-country", fx_country_arg(s),
             "-transport", "h2" if upstream else s.fx_transport,
             "-ip-version", s.fx_ip_version]
        if off:
            a.append("-off")
        if upstream:
            a += ["-upstream", upstream]
        return a

    def start(self, s, off: bool = False, upstream: str = None):
        """Starts the core. With off=True it only manages accounts and locations: the proxy stays closed and
        nothing connects to Mozilla until an account signs in. upstream = "127.0.0.1:port" of a SOCKS5 exit."""
        if not os.path.isfile(self.exe):
            raise FileNotFoundError(self.exe)
        os.makedirs(self.data_dir, exist_ok=True)
        self.addr = self.token = None
        # A token left by an earlier run must never be mistaken for this run's.
        try:
            os.remove(os.path.join(self.data_dir, "local-api.token"))
        except FileNotFoundError:
            pass
        except OSError as e:
            self.log(f"fxcore: could not remove the old token: {e}")
        args = self.build_args(s, off, upstream)
        self.log("exec: firefox core " + " ".join(args[1:]))
        kw = {}
        if IS_WIN:
            kw["creationflags"] = NO_WINDOW
        env = child_env()
        env["HOME"] = self.data_dir
        self.proc = p = subprocess.Popen(
            args, cwd=self.data_dir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, **kw)
        threading.Thread(target=self._pump, args=(p,), daemon=True, name="firefox-log").start()

    def _pump(self, p):
        try:
            for raw in iter(p.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("FXCORE_READY "):
                    a = line[len("FXCORE_READY "):].strip()
                    self.token = self._read_token()
                    self.addr = a
                elif line:
                    self.log(line)
        except Exception:
            pass
        try:
            code = p.wait(timeout=3)
        except Exception:
            code = None
        self.log(f"firefox core exited (code {code if code is not None else 'unknown'})")

    def _read_token(self):
        f = os.path.join(self.data_dir, "local-api.token")
        for _ in range(20):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    t = fh.read().strip()
                if t:
                    return t
            except OSError:
                pass
            time.sleep(0.1)
        return None

    def await_api(self, timeout: float = 20.0) -> bool:
        """Waits until the API address and token are known; False when the process died or timeout passed."""
        end = time.time() + timeout
        while time.time() < end:
            if self.api_ready:
                return True
            if not self.alive:
                return False
            time.sleep(0.15)
        return self.api_ready

    # -------------------------------------------------------------- stop
    def stop(self, grace: float = 1.5, fast: bool = False):
        """Closing stdin stops the core cleanly (Windows has no SIGTERM); terminate() / kill() are the fallbacks.
        fast=True ends it at once (TerminateProcess, no grace period) like the other cores: used when the
        session ends, so disconnecting / quitting is not slowed down by the clean shutdown."""
        p, self.proc = self.proc, None
        self.addr = self.token = None
        if p is None:
            return
        if fast:
            try:
                if p.poll() is None:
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
                    p.wait(timeout=2)   # a new core must never meet the old one's lock or port
            except Exception:
                pass
            return
        try:
            if p.stdin:
                p.stdin.close()
        except Exception:
            pass
        try:
            p.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            p.terminate()
            p.wait(timeout=2)
        except Exception:
            try:
                p.kill()
                # a new core must never meet the old one's lock or port
                p.wait(timeout=2)
            except Exception:
                pass

    # --------------------------------------------------------------- API
    def call(self, method: str, path: str, body=None, timeout: float = 15.0, limit: int = FX_API_LIMIT):
        """One HTTP request to the core's private API ("/api" + path); None when it cannot be reached."""
        a, t = self.addr, self.token
        if not a or not t:
            return None
        import http.client
        host, _, port = a.rpartition(":")
        try:
            conn = http.client.HTTPConnection(host, int(port), timeout=timeout)
        except ValueError:
            return None
        try:
            headers = {"X-Local-Token": t, "Accept": "application/json", "Connection": "close"}
            payload = None
            if method != "GET":
                payload = json.dumps(body if body is not None else {}).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, "/api" + path, body=payload, headers=headers)
            resp = conn.getresponse()
            data = resp.read(limit)
            return FxResp(resp.status, data)
        except Exception:
            return None
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def status(self):
        r = self.call("GET", "/status", timeout=8)
        return r.json() if r is not None and r.ok else None

    def locations(self):
        """List of FxLocation, or None when the core cannot be reached."""
        r = self.call("GET", "/locations", timeout=45)
        j = r.json() if r is not None and r.ok else None
        if not isinstance(j, dict) or not isinstance(j.get("locations"), list):
            return None
        out = []
        for o in j["locations"]:
            if not isinstance(o, dict):
                continue
            code = str(o.get("code", "")).upper()
            if len(code) == 2:
                out.append(FxLocation(code, str(o.get("name") or code), str(o.get("city", "")),
                                      bool(o.get("recommended")), int(o.get("ping_ms") or 0),
                                      str(o.get("ping_error", ""))))
        return out

    def ping_locations(self) -> bool:
        """Measures the delay of every location through the running tunnel (the core answers 409 when it is off)."""
        r = self.call("POST", "/locations/ping", {"fresh": True}, timeout=150)
        return r is not None and r.ok

    def account_list(self):
        """(accounts, threshold_percent) or None."""
        r = self.call("GET", "/accounts")
        j = r.json() if r is not None and r.ok else None
        if not isinstance(j, dict):
            return None
        thr = float(j.get("switch_threshold_percent", 95.0) or 95.0)
        out = []
        for o in j.get("accounts") or []:
            if not isinstance(o, dict):
                continue
            u = o.get("usage") if isinstance(o.get("usage"), dict) else {}
            reset = str(u.get("reset_at", ""))[:10]
            out.append(FxAccountInfo(
                id=str(o.get("id", "")), email=str(o.get("email", "")), status=str(o.get("status", "")),
                reason=str(o.get("reason", "")), used_percent=float(o.get("used_percent") or 0.0),
                active=bool(o.get("active")), unlimited=bool(u.get("unlimited")),
                limit_bytes=int(u.get("limit_bytes") or 0), remaining_bytes=int(u.get("remaining_bytes") or 0),
                reset_date="" if reset.startswith("0001") else reset,
                enabled=bool(o.get("enabled", True)), has_password=bool(o.get("has_password"))))
        return out, thr

    def accounts(self):
        al = self.account_list()
        return al[0] if al else None

    # ----------------------------------------------------------- sign-in
    def sign_in_start(self, email: str, password: str):
        return _fx_sign_in_of(self.call("POST", "/signin", {"email": email, "password": password}))

    def sign_in_get(self, sid: str):
        return _fx_sign_in_of(self.call("GET", f"/signin/{sid}"))

    def sign_in_answer(self, sid: str, value: str):
        return _fx_sign_in_of(self.call("POST", f"/signin/{sid}", {"value": value}))

    def sign_in_cancel(self, sid: str):
        self.call("DELETE", f"/signin/{sid}")

    def remove_account(self, aid: str) -> bool:
        r = self.call("DELETE", f"/accounts/{_qid(aid)}")
        return r is not None and r.ok

    # ------------------------------------------------- account management
    def set_account_order(self, ids) -> FxOp:
        """Puts the accounts in this order; ids must list every stored account once."""
        return _fx_op(self.call("POST", "/accounts/order", {"ids": [str(i) for i in ids]}))

    def set_account_enabled(self, aid: str, enabled: bool) -> FxOp:
        """Takes an account in or out of rotation."""
        return _fx_op(self.call("POST", f"/accounts/{_qid(aid)}/enabled", {"enabled": bool(enabled)}))

    def refresh_account(self, aid: str) -> FxOp:
        """Asks Mozilla for the data the account has left now (needs a way to Mozilla: can take a while)."""
        return _fx_op(self.call("POST", f"/accounts/{_qid(aid)}/refresh", {}, timeout=70))

    def activate_account(self, aid: str) -> FxOp:
        """Switches the running tunnel to this account now. Only meaningful while a session runs."""
        return _fx_op(self.call("POST", f"/accounts/{_qid(aid)}/activate", {}, timeout=30))

    def set_switch_threshold(self, percent: float) -> FxOp:
        """Share of an account's data (percent) after which the next account takes over. The core keeps every
        setting when it takes the whole settings object back, so the current one is read, one number changed,
        and sent again."""
        r = self.call("GET", "/settings")
        cur = r.json() if r is not None and r.ok else None
        cfg = cur.get("config") if isinstance(cur, dict) else None
        if not isinstance(cfg, dict):
            return FxOp(False)
        acc = cfg.get("accounts")
        if not isinstance(acc, dict):
            acc = cfg["accounts"] = {}
        acc["switch_threshold_percent"] = float(percent)
        return _fx_op(self.call("PUT", "/settings", {"config": cfg}, timeout=20))

    def sign_in_again(self, account_id: str):
        """Signs an account in again with the password the core keeps, so at most a code is asked. When the core
        has no password for it the answer is FxSignIn(step="failed", error_code="need_password")."""
        r = self.call("POST", "/signin", {"account_id": account_id})
        if r is None:
            return None
        if r.code == 409:
            return FxSignIn("", "failed", "", "", "need_password", "")
        return _fx_sign_in_of(r)

    # ------------------------------------------------------------ backup
    # (browser sign-in, /signin/browser*, is deliberately not ported: see the project decisions)
    def backup_export(self):
        """The backup file (a zip of the account data) as bytes, or None."""
        r = self.call("GET", "/backup", timeout=30, limit=20_000_000)
        return r.bytes if r is not None and r.ok else None

    @staticmethod
    def _backup_body(zip_bytes: bytes) -> dict:
        import base64
        return {"data": base64.b64encode(zip_bytes).decode("ascii")}

    def backup_inspect(self, zip_bytes: bytes) -> FxBackupPeek:
        """Says which accounts a backup holds, without taking anything in."""
        r = self.call("POST", "/backup/inspect", self._backup_body(zip_bytes), timeout=30)
        if r is None:
            return FxBackupPeek(False)
        if not r.ok:
            return FxBackupPeek(False, error=r.error_text())
        j = r.json()
        out = []
        for o in (j.get("accounts") if isinstance(j, dict) else None) or []:
            if isinstance(o, dict):
                out.append(FxBackupAccount(str(o.get("email", "")), bool(o.get("has_password")),
                                           bool(o.get("exists"))))
        return FxBackupPeek(True, out)

    def backup_import(self, zip_bytes: bytes) -> FxBackupDone:
        """Takes a backup's accounts in."""
        r = self.call("POST", "/backup/import", self._backup_body(zip_bytes), timeout=60)
        if r is None:
            return FxBackupDone(False)
        if not r.ok:
            return FxBackupDone(False, error=r.error_text())
        j = r.json()
        j = j if isinstance(j, dict) else {}
        return FxBackupDone(True, int(j.get("added") or 0), int(j.get("updated") or 0))


# --------------------------------------- process-wide Firefox helper (object Fx in FirefoxCore.kt)
FX_LOCATIONS_FILE = os.path.join(DATA_DIR, "fx_locations.json")   # outside FX_DATA_DIR: the core owns that folder


class _FxManager:
    """Everything about the Firefox core that is not the VPN session itself: the data folder, whether an account
    exists, and a short-lived "management" core (proxy off) that the sign-in screen and the location list talk
    to while the VPN is not running. `session` is set by the controller while its own fxcore runs (stage 3)."""

    def __init__(self):
        self.session = None            # FirefoxCore of the running VPN session, or None
        self.cached_accounts = None    # list[FxAccountInfo] as last read (the screen opens with it at once)
        self._adhoc = None
        self._adhoc_upstream = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------ state
    @staticmethod
    def data_dir() -> str:
        return FX_DATA_DIR

    @staticmethod
    def live_upstream():
        """"127.0.0.1:port" of the running tunnel's exit while a non-Firefox route is connected, else None."""
        if not _ACTIVE:
            return None
        c = _ACTIVE[0]
        s = c.cfg()
        if c.phase != "connected" or uses_firefox(s):
            return None
        return f"127.0.0.1:{exit_port(s)}"

    @property
    def session_running(self) -> bool:
        s = self.session
        return s is not None and s.alive

    def peek(self):
        """A core whose API is up right now (never starts one), or None."""
        s = self.session
        if s is not None and s.alive and s.api_ready:
            return s
        with self._lock:
            a = self._adhoc
        return a if a is not None and a.alive and a.api_ready else None

    def account_count(self) -> int:
        try:
            d = os.path.join(FX_DATA_DIR, "accounts")
            return sum(1 for n in os.listdir(d) if os.path.isdir(os.path.join(d, n)))
        except OSError:
            return 0

    @property
    def has_account(self) -> bool:
        return self.account_count() > 0

    # -------------------------------------------------------- management
    def with_api(self, block, s=None, log=print):
        """Runs block(core) against a core whose API answers: the VPN session's own while it runs, else a
        management core started for the purpose (kept until release_management). None when no core could be
        reached. Blocking: call it from a worker thread, never from the UI thread."""
        running = self.session
        if running is not None and running.alive:
            # The session owns the data folder while it runs: never start a second core.
            return block(running) if running.await_api(20.0) else None
        # Connected through Aether, Psiphon or Tor the app itself is outside the VPN, so the account calls to
        # Mozilla (filtered on many networks) go through that tunnel's local SOCKS exit.
        up = self.live_upstream()
        with self._lock:
            cur = self._adhoc
            if cur is not None and cur.alive and self._adhoc_upstream != up:
                cur.stop()
                self._adhoc, cur = None, None
            if cur is None or not cur.alive:
                cur = FirefoxCore(log=log)
                try:
                    cur.start(s or S, off=True, upstream=up)
                    self._adhoc, self._adhoc_upstream = cur, up
                except Exception as e:
                    log(f"Could not start the Firefox core: {e}")
                    cur = None
        if cur is None:
            return None
        if not cur.await_api(20.0):
            # Dead or stuck: drop it, so the next try (the screen retries by itself) starts a fresh core.
            with self._lock:
                if self._adhoc is cur:
                    self._adhoc = None
            cur.stop()
            return None
        r = block(cur)
        if r is None and not cur.alive:
            with self._lock:
                if self._adhoc is cur:
                    self._adhoc = None
        return r

    def release_management(self):
        """Stops the management core (the VPN session's core is left alone)."""
        with self._lock:
            c, self._adhoc = self._adhoc, None
        if c is not None:
            c.stop()


Fx = _FxManager()


class FxLocationCache:
    """What the Firefox location list holds when no core could be asked: the last list that was fetched."""

    @staticmethod
    def load(path: str = None) -> list:
        try:
            with open(path or FX_LOCATIONS_FILE, "r", encoding="utf-8") as f:
                arr = json.load(f)
            return [FxLocation(str(o["c"]).upper(), str(o.get("n") or o["c"]), str(o.get("t", "")),
                               bool(o.get("r")))
                    for o in arr if isinstance(o, dict) and len(str(o.get("c", ""))) == 2]
        except Exception:
            return []

    @staticmethod
    def save(locs, path: str = None):
        path = path or FX_LOCATIONS_FILE
        arr = [{"c": l.code, "n": l.name, "t": l.city, "r": l.recommended} for l in locs]
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(arr, f, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            pass


FX_FATAL_FAILURES = {   # /status "connect_failure" values that retrying cannot fix -> i18n key (TunnelService.kt)
    "sign_in": "fx_err_sign_in", "quota": "fx_err_quota", "not_entitled": "fx_err_not_entitled",
    "region": "fx_err_region", "location_refused": "fx_err_location",
}


def fx_wait_connected(fx, port: int, stop, log=print, timeout: float = 150.0, poll: float = 0.5) -> bool:
    """Waits until fxcore has really opened a session to Mozilla (port of startFirefox's wait loop).
    True = connected. False = failed/timeout/stopped (caller may retry or fall back).
    Raises Fatal(<fx_err_* key>) for problems retrying cannot fix. The core gives up a connection attempt
    after about a minute by itself, so 150 s is a little more. Blocking: call from the worker thread."""
    deadline = time.time() + timeout
    while not stop.is_set() and time.time() < deadline:
        if not fx.alive:
            return False
        if not fx.api_ready:
            stop.wait(0.3)
            continue
        st = fx.status()
        if isinstance(st, dict):
            state = st.get("state") if isinstance(st.get("state"), dict) else {}
            phase = str(state.get("phase") or "")
            code = str(state.get("code") or "")
            failure = str(st.get("connect_failure") or "")
            if code == "no_accounts":
                raise Fatal("fx_err_no_account")
            if code == "no_usable_account":
                log("Firefox VPN: no usable account: " + str(state.get("message") or ""))
                raise Fatal("fx_err_no_usable")
            if failure in FX_FATAL_FAILURES:
                raise Fatal(FX_FATAL_FAILURES[failure])
            if failure:
                log(f"Firefox VPN: connecting failed ({failure})")
                return False
            if phase == "running" and not st.get("connect_pending") \
                    and st.get("proxy") is not None and port_open(port):
                log("Firefox VPN: connected to Mozilla")
                return True
        stop.wait(poll)
    return False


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
        self._fx = None                  # FirefoxCore of this session (routes firefox / aether_firefox)
        self._fx_chained = False         # route firefox: Mozilla was not reachable directly, Aether feeds fxcore now
        self._singbox = None
        self._sb_started = False
        self._tun_busy = False           # the adapter is being recycled: not a crash
        self._gateway = ShareGateway(lambda m: self._log(m))   # one shared address + port (optional)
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
        self._fx_chained = False         # every session starts with the direct way (Android: fxChained = false)
        LOCAL["host"] = local_of(socks_bind(s))
        tries = s.tries()
        if not route_of(s).no_warp and identity_missing() and not _identity_files(_identity_dir()):
            # First registration goes through api.cloudflareclient.com, which the network often resets:
            # give it more attempts before giving up.
            tries = max(tries, 8)
            self._log("no WARP identity yet: registration may need several attempts")
        failures = cycle = 0
        ever_up = force_fresh = False
        self._psi_slot = 0
        self._net_changed.clear()
        clear_cache_if_new_network(self._log)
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
                    if s.mode == "vpn":
                        threading.Thread(target=self._stats, args=(stats_stop,), daemon=True, name="8vpn-stats").start()
                    try:
                        reason = self._monitor(s)
                    finally:
                        stats_stop.set()
                    if self._stop.is_set():
                        break
                    self._log(f"link lost: {reason}")
                    self.ping.emit(-1)
                    self.traffic.emit(0, 0)
                    self.exit_info.emit("")
                    self.speed.emit(-1)
                    self._teardown()
                    if reason == "network":
                        # Wi-Fi <-> Ethernet (or a new router / another operator): the old sockets are
                        # dead, and the gateway and server name that suited the old network may be a
                        # poor (or blocked) choice on the new one, so reconnect at once with a fresh
                        # scan and without the saved server name.
                        self.message.emit("r_network")
                        self._log("Network changed: reconnecting right away with a fresh scan")
                        force_fresh = True
                        _clear_aether_sni_cache()
                        self._sleep(s.retry_s())
                        continue
                    if reason == "rescan":
                        self.message.emit("r_rescan")
                        self._log("Rescan requested: restarting the core with a fresh scan")
                        force_fresh = True
                        _clear_aether_sni_cache()
                        self._sleep(1.0)
                        continue
                    self.message.emit(reason)
                    # The gateway that just dropped is often the very one being throttled.
                    if s.fresh_after_drop:
                        force_fresh = True
                    # QUIC (h3) is often cut by the network after a few seconds, so alternate between
                    # h3 and h2 on each drop to find one that stays up.
                    r = route_of(s)
                    if r.family == "aether" and not r.no_warp and not r.uses_firefox and s.protocol in ("masque", "mim"):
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
                            # Firefox routes: the core did not start / did not answer (own, more helpful text)
                            self.message.emit("fx_core_failed" if route_of(s).name in ("firefox", "aether_firefox")
                                              else "connect_failed")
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

    def _bring_up(self, s, fresh: bool) -> bool:
        if not (IS_WIN or IS_LINUX):
            raise Fatal("windows_only")
        fx_route = uses_firefox(s)
        if not os.path.exists(AETHER_EXE) and (not fx_route or route_of(s).name == "aether_firefox"):
            raise Fatal("core_missing")
        if fx_route:
            if not os.path.exists(FXCORE_EXE):
                raise Fatal("core_missing")
            if not Fx.has_account:
                raise Fatal("fx_err_no_account")
        vpn = s.mode == "vpn"
        if vpn:
            if not (os.path.exists(SINGBOX_EXE) and (os.path.exists(WINTUN_DLL) or not IS_WIN)):
                raise Fatal("core_missing")
            if not is_admin():
                raise Fatal("need_admin")
        r = route_of(s)
        ports = {s.socks_port, exit_port(s)} | inner_ports(s)
        if http_on(s):
            ports.add(s.http_port)
        if fx_route:
            Fx.release_management()   # the session's core takes over the data folder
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

        # 1) Aether
        if not self._launch_core(s, fresh):
            return False
        self._log("core is ready")

        # 2) mode specific part
        if vpn:
            return self._start_tun(s) and self._after_tun(s)
        if s.system_proxy:
            if uses_firefox(s):
                addr = f"socks={local_of(socks_bind(s))}:{s.socks_port}"   # WinINET SOCKS form; fxcore is SOCKS5 only
            else:
                addr = f"{local_of(http_bind(s))}:{s.http_port}"
            set_system_proxy(addr)
            self._proxy_on = True
            self._log(f"system proxy set to {addr}")
        return True

    def _launch_core(self, s, fresh: bool) -> bool:
        """Starts the core of the route and waits until the exit port really carries data.
        firefox: fxcore directly; if Mozilla cannot be reached and fx_fallback is on, the same session is tried
        through Aether (-> _launch_chained). aether_firefox: always through Aether. Anything else: aether.exe.
        Fatal(<fx_err_*>) (no account, quota, ...) is never retried and never falls back."""
        r = route_of(s)
        if r.name == "firefox":
            if not self._fx_chained:
                if self._launch_firefox(s):
                    # Mozilla answered, but on some networks the path is throttled after the handshake
                    # (connected, yet only a few KB/s). Check real throughput before saying Connected.
                    if not (s.fx_fallback and os.path.exists(AETHER_EXE)) or self._fx_flows(s):
                        return True
                    if self._stop.is_set():
                        return False
                    self._log("Mozilla is reachable but throttled on this network: trying through Aether")
                    self._stop_fx()
                    self._fx_chained = True
                else:
                    if self._stop.is_set() or not s.fx_fallback:
                        return False
                    if not os.path.exists(AETHER_EXE):
                        self._log("Firefox VPN: Aether is missing, so the fallback through Aether is not possible")
                        return False
                    self._log("Mozilla could not be reached directly: trying through Aether")
                    self._stop_fx()
                    self._fx_chained = True
            if self._launch_chained(s, fresh):
                return True
            self._fx_chained = False   # the direct way gets another chance on the next attempt
            return False
        if r.name == "aether_firefox":
            return self._launch_chained(s, fresh)
        return self._launch_aether(s, fresh)

    FX_MIN_BPS = 20 * 1024   # below this the direct Mozilla path counts as throttled (bytes/s)

    def _fx_flows(self, s) -> bool:
        """True when data really moves through fxcore's SOCKS port at a usable speed. Two short downloads;
        one good one is enough. A probe that fails outright (no answer) also counts as not flowing."""
        port = exit_port(s)
        for _ in range(2):
            if self._stop.is_set():
                return True
            r = socks_download(port, "speed.cloudflare.com", "/__down?bytes=300000", 300_000, 8)
            if r and r[0] == 200 and r[1] > 0 and r[2] > 0:
                bps = r[1] * 1000 / r[2]
                self._log(f"Firefox VPN: direct path carries {int(bps / 1024)} KB/s")
                if bps >= self.FX_MIN_BPS:
                    return True
            else:
                self._log("Firefox VPN: direct path did not carry the test download")
        return False

    def _launch_chained(self, s, fresh: bool) -> bool:
        """Aether first, on its own loopback port (AETHER_FX_PORT); fxcore then reaches Mozilla through it
        (-upstream; h3 becomes h2 in FirefoxCore.build_args). Port of startChained (TunnelService.kt)."""
        inner = Eff(s)
        inner.over(route="aether", socks_port=AETHER_FX_PORT, socks_share=False, http_enabled=False,
                   http_share=False, system_proxy=False)
        if not self._launch_aether(inner, fresh):
            return False
        self._log("Aether is up, starting Firefox VPN behind it")
        return self._launch_firefox(s, upstream=f"127.0.0.1:{AETHER_FX_PORT}")

    def _launch_aether(self, s, fresh: bool) -> bool:
        """Starts aether.exe (s may be the inner settings of a chained start) and waits until its exit port really
        carries data."""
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
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW, env=child_env())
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

    def _launch_firefox(self, s, upstream: str = None) -> bool:
        """Runs fxcore.exe (behind Aether when upstream is given) and waits until it has a session to Mozilla.
        Fatal(<fx_err_*>) from fx_wait_connected propagates (no retry). Does not touch self._aether."""
        self._stop_fx()
        core = FirefoxCore(log=self._log)
        try:
            core.start(s, upstream=upstream)
        except Exception as e:
            self._log(f"Could not start the Firefox core: {e}")
            return False
        self._fx = core
        Fx.session = core
        return fx_wait_connected(core, s.socks_port, self._stop, self._log)

    def _stop_fx(self):
        c, self._fx = self._fx, None
        if Fx.session is c or c is not None:
            Fx.session = None
        if c is not None:
            c.stop(fast=True)

    def _after_tun(self, s) -> bool:
        """Psiphon without a tunnel underneath opens its connections BEFORE the TUN exists. Windows then
        pulls those running connections into the new adapter, where sing-box has never seen their start,
        and they die silently (Connected, but no ping and no data). So once the adapter is up, the core
        is started again: Psiphon's new connections are made with the TUN in place and leave directly."""
        fam = route_of(s).family
        if fam == "firefox" and self._fx_chained:
            return True   # fxcore only talks to Aether on loopback (no connection to the adapter): nothing to redo
        if fam not in ("psiphon", "firefox"):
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
            self._stop_fx()
            kill_leftovers(lambda m: None, HELPER_PROCS)
            ports = {s.socks_port, exit_port(s)} | inner_ports(s)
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
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW, env=child_env())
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
        """After a drop: wait (without using connection attempts) until the PC has a default network."""
        if not (IS_WIN or IS_LINUX):
            return
        logged = False
        while not self._stop.is_set() and net_signature() is None:
            if not logged:
                self._log("No network. Waiting for it to come back")
                logged = True
            self._sleep(2)

    def _keep_awake(self, stop_ev):
        """Keeps the PC from going to sleep while connected (Windows: the thread that sets the flag must stay alive;
        Linux: a systemd-inhibit lock held by a helper process)."""
        if IS_LINUX:
            exe = shutil.which("systemd-inhibit")
            if not exe:
                return
            p = None
            try:
                p = subprocess.Popen([exe, "--what=sleep", "--who=8 VPN", "--why=VPN is connected", "--mode=block",
                                      "sleep", "infinity"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     env=child_env())
                stop_ev.wait()
            except Exception:
                pass
            finally:
                if p is not None:
                    try:
                        p.kill()
                    except Exception:
                        pass
            return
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
                elif last and cur != last:
                    # still connecting (or paused) when the network changed: the saved gateway and
                    # server name belong to the old network, so they are cleared here as well
                    _clear_aether_sni_cache()
                last = cur
            stop_ev.wait(3)

    def _core_dead(self, s) -> str:
        if self._core_busy:
            return ""
        r = route_of(s)
        fx_used = r.uses_firefox == 1
        # Aether runs: on its own routes, and under fxcore (aether_firefox, or firefox after the fallback).
        aether_used = (not fx_used) or r.name == "aether_firefox" or self._fx_chained
        if fx_used and (self._fx is None or not self._fx.alive):
            return "r_core"
        if aether_used and (self._aether is None or self._aether.poll() is not None):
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
            # TUN first (removes the routes), then the core, then the system proxy.
            had = False
            for attr in ("_singbox", "_aether"):
                p = getattr(self, attr)
                setattr(self, attr, None)
                if p is not None:
                    had = True
                    self._kill(p)
            if self._fx is not None:
                had = True
                self._stop_fx()
            if self._proxy_on:
                restore_system_proxy()
                self._proxy_on = False
            if had:  # Psiphon/Tor helpers can outlive aether and keep ports busy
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

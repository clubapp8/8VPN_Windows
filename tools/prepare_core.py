"""Downloads Aether, sing-box, Wintun and the Tor Expert Bundle and lays them out in ./core
(used by the GitHub workflow).

    core/aether.exe, core/pt/...   (whole Aether folder: Psiphon transports live in pt/)
    core/sing-box.exe
    core/wintun.dll
    core/tor/tor.exe, core/tor/pluggable_transports/   (real Tor with a control port: SIGNAL NEWNYM;
                                                        pt_config.json carries Tor's own built-in bridges)
    core/versions.txt
"""
import json
import os
import shutil
import sys
import tarfile
import urllib.request
import zipfile

AETHER_REF = os.environ.get("AETHER_REF", "v2.4.0")
SINGBOX_VERSION = os.environ.get("SINGBOX_VERSION", "1.13.21")
WINTUN_VERSION = os.environ.get("WINTUN_VERSION", "0.14.1")
TOR_VERSION = os.environ.get("TOR_VERSION", "16.0.3")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE, DL = os.path.join(ROOT, "core"), os.path.join(ROOT, "dl")


def curl(url, dest):
    """Windows' curl uses Schannel, so it validates chains that Python's bundled OpenSSL rejects."""
    import subprocess
    exe = shutil.which("curl") or "curl"
    r = subprocess.run([exe, "-sSL", "--fail", "--retry", "2", "--max-time", "600",
                        "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) 8vpn-build",
                        "-o", dest, url])
    if r.returncode != 0 or not os.path.exists(dest) or os.path.getsize(dest) == 0:
        raise SystemExit(f"curl exit {r.returncode} for {url}")


def get(url, dest, headers=None, tries=4):
    import time
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) 8vpn-build"
    last = None
    for i in range(1, tries + 1):
        print(f"GET {url} (try {i}/{tries})", flush=True)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, **(headers or {})})
            with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
                shutil.copyfileobj(r, f)
            print("  ->", os.path.getsize(dest), "bytes", flush=True)
            return
        except Exception as e:  # noqa: BLE001
            last = e
            print("  failed:", e, flush=True)
            # Networks with a TLS-inspecting middlebox make urllib fail with CERTIFICATE_VERIFY_FAILED
            # while curl (Schannel) still works, so fall back to it before retrying.
            try:
                curl(url, dest)
                print("  ->", os.path.getsize(dest), "bytes (curl)", flush=True)
                return
            except SystemExit as e2:
                last = e2
                print("  curl also failed:", e2, flush=True)
            time.sleep(3 * i)
    raise SystemExit(f"download failed after {tries} tries: {url}\n{last}")


def unzip(path, to):
    with zipfile.ZipFile(path) as z:
        z.extractall(to)


def find(root, name):
    for d, _, files in os.walk(root):
        if name in files:
            return os.path.join(d, name)
    raise SystemExit(f"{name} not found under {root}")


def aether_asset_url():
    base = f"https://github.com/CluvexStudio/Aether/releases/download/{AETHER_REF}/aether-windows-x86_64.zip"
    try:  # ask the API for the real asset name first (in case it was renamed)
        h = {"Accept": "application/vnd.github+json"}
        if os.environ.get("GITHUB_TOKEN"):
            h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
        req = urllib.request.Request(
            f"https://api.github.com/repos/CluvexStudio/Aether/releases/tags/{AETHER_REF}", headers={"User-Agent": "8vpn-build", **h})
        data = json.load(urllib.request.urlopen(req, timeout=60))
        names = [a for a in data.get("assets", []) if a["name"].lower().endswith(".zip")]
        for a in names:
            n = a["name"].lower()
            if "windows" in n and ("x86_64" in n or "amd64" in n or "x64" in n) and "legacy" not in n:
                return a["browser_download_url"]
        print("assets seen:", [a["name"] for a in data.get("assets", [])])
    except Exception as e:
        print("release lookup failed, using the default name:", e)
    return base


def tor_bundle():
    """The Tor Expert Bundle: tor.exe plus geoip data (real Tor, so the control port exists)."""
    name = f"tor-expert-bundle-windows-x86_64-{TOR_VERSION}.tar.gz"
    dest = os.path.join(DL, "tor.tar.gz")
    for url in (f"https://dist.torproject.org/torbrowser/{TOR_VERSION}/{name}",
                f"https://archive.torproject.org/tor-package-archive/torbrowser/{TOR_VERSION}/{name}"):
        try:
            get(url, dest, tries=2)
            return dest
        except SystemExit as e:
            print("  mirror failed:", e, flush=True)
    raise SystemExit(f"could not download the Tor Expert Bundle {TOR_VERSION}")


def unpack_tor(tar_path):
    """Extracts the whole bundle's tor/ folder (tor.exe, pluggable_transports/ with lyrebird.exe,
    conjure-client.exe and pt_config.json - the file holding the built-in bridges) into core/tor,
    plus geoip/geoip6 and the licence texts into core/LICENSES."""
    tor_src = os.path.join(DL, "tor")
    with tarfile.open(tar_path, "r:gz") as t:
        try:
            t.extractall(tor_src, filter="data")
        except TypeError:      # Python < 3.11.4 has no extraction filter
            t.extractall(tor_src)
    tor_exe = find(tor_src, "tor.exe")
    # copytree keeps the sibling pluggable_transports/ folder: pt_config.json (the Tor Project's own
    # built-in bridges) and the PT binaries the torrc points at.
    shutil.copytree(os.path.dirname(tor_exe), os.path.join(CORE, "tor"), dirs_exist_ok=True)
    if not os.path.exists(os.path.join(CORE, "tor", "pluggable_transports", "pt_config.json")):
        print("WARNING: pt_config.json is missing - built-in bridges will not be available.")
    geoip = find(tor_src, "geoip")
    shutil.copy2(geoip, os.path.join(CORE, "tor", "geoip"))
    geoip6 = os.path.join(os.path.dirname(geoip), "geoip6")
    if os.path.exists(geoip6):
        shutil.copy2(geoip6, os.path.join(CORE, "tor", "geoip6"))
    lic_dir = os.path.join(CORE, "LICENSES")
    os.makedirs(lic_dir, exist_ok=True)
    for name in ("tor", "lyrebird"):   # BSD-3 and GPL-3 texts ship in the bundle's docs/
        doc = os.path.join(tor_src, "docs", name + ".txt")
        if os.path.exists(doc):
            shutil.copy2(doc, os.path.join(lic_dir, name + "-LICENSE.txt"))


def main():
    shutil.rmtree(CORE, ignore_errors=True)
    shutil.rmtree(DL, ignore_errors=True)
    os.makedirs(CORE)
    os.makedirs(DL)

    get(aether_asset_url(), os.path.join(DL, "aether.zip"))
    get(f"https://github.com/SagerNet/sing-box/releases/download/v{SINGBOX_VERSION}/sing-box-{SINGBOX_VERSION}-windows-amd64.zip",
        os.path.join(DL, "singbox.zip"))
    get(f"https://www.wintun.net/builds/wintun-{WINTUN_VERSION}.zip", os.path.join(DL, "wintun.zip"))
    for n in ("aether", "singbox", "wintun"):
        unzip(os.path.join(DL, n + ".zip"), os.path.join(DL, n))
    aether_exe = find(os.path.join(DL, "aether"), "aether.exe")
    shutil.copytree(os.path.dirname(aether_exe), CORE, dirs_exist_ok=True)   # aether.exe + pt/ + ...
    shutil.copy2(find(os.path.join(DL, "singbox"), "sing-box.exe"), os.path.join(CORE, "sing-box.exe"))
    wt = [os.path.join(d, "wintun.dll") for d, _, fs in os.walk(os.path.join(DL, "wintun"))
          if "wintun.dll" in fs and os.path.basename(d).lower() == "amd64"]
    if not wt:
        raise SystemExit("wintun.dll (amd64) not found")
    shutil.copy2(wt[0], os.path.join(CORE, "wintun.dll"))

    # Tor: tor/tor.exe + geoip into core/tor (tor.exe is started by the app itself)
    unpack_tor(tor_bundle())

    with open(os.path.join(CORE, "versions.txt"), "w", encoding="utf-8") as f:
        f.write(f"aether={AETHER_REF}\nsingbox={SINGBOX_VERSION}\nwintun={WINTUN_VERSION}\ntor={TOR_VERSION}\n")

    print("\ncore/ now contains:")
    for d, _, fs in os.walk(CORE):
        for fn in fs:
            p = os.path.join(d, fn)
            print("  ", os.path.relpath(p, CORE), os.path.getsize(p))
    if not os.path.isdir(os.path.join(CORE, "pt")):
        print("WARNING: core/pt is missing - Psiphon and Tor routes will not work with this Aether archive.")


if __name__ == "__main__":
    sys.exit(main())

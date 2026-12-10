"""Lays out ./core (used by the GitHub workflows): Aether, sing-box, Wintun (Windows only) and fxcore.

TARGET_OS=windows (default) or TARGET_OS=linux (amd64). On Linux the programs have no .exe suffix and there is no
Wintun; sing-box comes as a .tar.gz.

Aether is built from source by the workflow (same repository and ref as the Android app, clubapp8/8_Aether@main)
and arrives in ./aether-dist (aether.exe, aether.exe.sha256, aether.ref and pt/). If ./aether-dist is missing,
AETHER_FROM_RELEASE=1 falls back to the upstream CluvexStudio release zip named by AETHER_REF (local use only).

    core/aether.exe, core/pt/...   (Psiphon and Tor transports live in pt/)
    core/sing-box.exe
    core/fxcore.exe                (Firefox VPN core, built by the workflow's fxcore job)
    core/wintun.dll
    core/versions.txt
"""
import hashlib
import json
import os
import shutil
import sys
import tarfile
import urllib.request
import zipfile

TARGET = os.environ.get("TARGET_OS", "windows").lower()      # windows | linux
LINUX = TARGET == "linux"
EXE = "" if LINUX else ".exe"
MAGIC = b"\x7fELF" if LINUX else b"MZ"                         # first bytes of a valid program
KIND = "Linux" if LINUX else "Windows"

AETHER_REPO = os.environ.get("AETHER_REPO", "clubapp8/8_Aether")
AETHER_REF = os.environ.get("AETHER_REF", "main")  # branch, tag or commit of AETHER_REPO
AETHER_RELEASE_TAG = os.environ.get("AETHER_RELEASE_TAG", "v2.4.8")  # only for AETHER_FROM_RELEASE=1
SINGBOX_VERSION = os.environ.get("SINGBOX_VERSION", "1.13.21")
WINTUN_VERSION = os.environ.get("WINTUN_VERSION", "0.14.1")

# fxcore(.exe) is built by the workflow's "fxcore" job and downloaded to ./fxcore-dist
# (fxcore(.exe) + .sha256 + fxcore.ref). FXCORE_EXE can point somewhere else for local builds.
# Set FXCORE_OPTIONAL=1 to continue without it (local development only).
FXCORE_REF_LABEL = os.environ.get("FXCORE_REF_LABEL", "")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE, DL = os.path.join(ROOT, "core"), os.path.join(ROOT, "dl")


def get(url, dest, headers=None, tries=4):
    import time
    ua = "Mozilla/5.0 (X11; Linux x86_64) 8vpn-build" if LINUX else "Mozilla/5.0 (Windows NT 10.0; Win64; x64) 8vpn-build"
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
    base = f"https://github.com/CluvexStudio/Aether/releases/download/{AETHER_RELEASE_TAG}/aether-windows-x86_64.zip"
    try:  # ask the API for the real asset name first (in case it was renamed)
        h = {"Accept": "application/vnd.github+json"}
        if os.environ.get("GITHUB_TOKEN"):
            h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
        req = urllib.request.Request(
            f"https://api.github.com/repos/CluvexStudio/Aether/releases/tags/{AETHER_RELEASE_TAG}", headers={"User-Agent": "8vpn-build", **h})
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


def place_aether():
    """Copies the workflow-built aether.exe and pt/ into core/ (checks MZ header and .sha256).
    Returns the source label "<repo>@<ref>@<commit>", or None when ./aether-dist is missing and
    AETHER_FROM_RELEASE=1 asks for the upstream release instead."""
    dist = os.environ.get("AETHER_DIST") or os.path.join(ROOT, "aether-dist")
    exe = os.path.join(dist, "aether" + EXE)
    if not os.path.isfile(exe):
        if os.environ.get("AETHER_FROM_RELEASE") == "1" and not LINUX:
            return None
        raise SystemExit(f"aether{EXE} not found at {exe} (the workflow's aether job builds it from "
                         f"{AETHER_REPO}@{AETHER_REF}; set AETHER_DIST to a local build, "
                         "or AETHER_FROM_RELEASE=1 to download the upstream release)")
    with open(exe, "rb") as f:
        if not f.read(4).startswith(MAGIC):
            raise SystemExit(f"{exe} is not a {KIND} executable")
    got = sha256_of(exe)
    sidecar = exe + ".sha256"
    if os.path.isfile(sidecar):
        want = open(sidecar, encoding="utf-8").read().split()[0].strip().lower()
        if want != got:
            raise SystemExit(f"aether{EXE} sha256 mismatch: expected {want}, got {got}")
    shutil.copy2(exe, os.path.join(CORE, "aether" + EXE))
    pt_src = os.path.join(dist, "pt")
    if os.path.isdir(pt_src):
        shutil.copytree(pt_src, os.path.join(CORE, "pt"), dirs_exist_ok=True)
    ref_file = os.path.join(dist, "aether.ref")
    ref = open(ref_file, encoding="utf-8").read().strip() if os.path.isfile(ref_file) else f"{AETHER_REPO}@{AETHER_REF}"
    print(f"aether{EXE} placed ({os.path.getsize(exe)} bytes, sha256 {got[:16]}..., {ref})")
    return ref


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def place_fxcore():
    """Copies fxcore.exe into core/ after checking it is a Windows exe and matches its .sha256 file.
    Returns (sha256, source ref) or None when it is missing and FXCORE_OPTIONAL=1."""
    src = os.environ.get("FXCORE_EXE") or os.path.join(ROOT, "fxcore-dist", "fxcore" + EXE)
    if not os.path.isfile(src):
        if os.environ.get("FXCORE_OPTIONAL") == "1":
            print(f"WARNING: {src} not found - continuing without fxcore{EXE} (FXCORE_OPTIONAL=1)")
            return None
        raise SystemExit(f"fxcore{EXE} not found at {src} (the workflow's fxcore job builds it; "
                         "set FXCORE_EXE to a local build, or FXCORE_OPTIONAL=1 to skip)")
    with open(src, "rb") as f:
        if not f.read(4).startswith(MAGIC):
            raise SystemExit(f"{src} is not a {KIND} executable")
    got = sha256_of(src)
    sidecar = src + ".sha256"
    if os.path.isfile(sidecar):
        want = open(sidecar, encoding="utf-8").read().split()[0].strip().lower()
        if want != got:
            raise SystemExit(f"fxcore{EXE} sha256 mismatch: expected {want}, got {got}")
    else:
        print(f"note: no fxcore{EXE}.sha256 next to the program, hash not verified")
    ref_file = os.path.join(os.path.dirname(src), "fxcore.ref")
    ref = open(ref_file, encoding="utf-8").read().strip() if os.path.isfile(ref_file) else FXCORE_REF_LABEL
    shutil.copy2(src, os.path.join(CORE, "fxcore" + EXE))
    print(f"fxcore{EXE} placed ({os.path.getsize(src)} bytes, sha256 {got[:16]}..., {ref or 'ref unknown'})")
    return got, ref


def get_first(urls, dest):
    """Downloads the first URL that works (release asset names differ a little between versions)."""
    last = None
    for u in urls:
        try:
            get(u, dest, tries=2)
            return u
        except SystemExit as e:
            last = e
    raise SystemExit(f"none of these downloads worked:\n  " + "\n  ".join(urls) + f"\n{last}")


def extract_tar(path, to):
    with tarfile.open(path) as t:
        try:
            t.extractall(to, filter="data")   # Python 3.12+
        except TypeError:
            t.extractall(to)


def main():
    shutil.rmtree(CORE, ignore_errors=True)
    shutil.rmtree(DL, ignore_errors=True)
    os.makedirs(CORE)
    os.makedirs(DL)

    if LINUX:
        base = f"https://github.com/SagerNet/sing-box/releases/download/v{SINGBOX_VERSION}/sing-box-{SINGBOX_VERSION}-linux-amd64"
        get_first([base + ".tar.gz", base + "-glibc.tar.gz", base + "-musl.tar.gz"], os.path.join(DL, "singbox.tar.gz"))
        extract_tar(os.path.join(DL, "singbox.tar.gz"), os.path.join(DL, "singbox"))
    else:
        get(f"https://github.com/SagerNet/sing-box/releases/download/v{SINGBOX_VERSION}/sing-box-{SINGBOX_VERSION}-windows-amd64.zip",
            os.path.join(DL, "singbox.zip"))
        get(f"https://www.wintun.net/builds/wintun-{WINTUN_VERSION}.zip", os.path.join(DL, "wintun.zip"))
        for n in ("singbox", "wintun"):
            unzip(os.path.join(DL, n + ".zip"), os.path.join(DL, n))

    aether_label = place_aether()
    if aether_label is None:   # AETHER_FROM_RELEASE=1: upstream release zip (not the fork), Windows only
        get(aether_asset_url(), os.path.join(DL, "aether.zip"))
        unzip(os.path.join(DL, "aether.zip"), os.path.join(DL, "aether"))
        aether_exe = find(os.path.join(DL, "aether"), "aether.exe")
        shutil.copytree(os.path.dirname(aether_exe), CORE, dirs_exist_ok=True)   # aether.exe + pt/ + ...
        aether_label = f"CluvexStudio/Aether@{AETHER_RELEASE_TAG} (release)"
    sb = find(os.path.join(DL, "singbox"), "sing-box" + EXE)
    with open(sb, "rb") as f:
        if not f.read(4).startswith(MAGIC):
            raise SystemExit(f"{sb} is not a {KIND} executable")
    shutil.copy2(sb, os.path.join(CORE, "sing-box" + EXE))
    if not LINUX:
        wt = [os.path.join(d, "wintun.dll") for d, _, fs in os.walk(os.path.join(DL, "wintun"))
              if "wintun.dll" in fs and os.path.basename(d).lower() == "amd64"]
        if not wt:
            raise SystemExit("wintun.dll (amd64) not found")
        shutil.copy2(wt[0], os.path.join(CORE, "wintun.dll"))
    fx = place_fxcore()
    with open(os.path.join(CORE, "versions.txt"), "w", encoding="utf-8") as f:
        f.write(f"aether={aether_label}\nsingbox={SINGBOX_VERSION}\n")
        if not LINUX:
            f.write(f"wintun={WINTUN_VERSION}\n")
        if fx:
            f.write(f"fxcore={fx[1]}\nfxcore_sha256={fx[0]}\n")

    if LINUX:   # the cores must be runnable
        for d, _, fs in os.walk(CORE):
            for fn in fs:
                if fn.endswith((".txt", ".sha256", ".ref", ".pem")):
                    continue
                os.chmod(os.path.join(d, fn), 0o755)

    print("\ncore/ now contains:")
    for d, _, fs in os.walk(CORE):
        for fn in fs:
            p = os.path.join(d, fn)
            print("  ", os.path.relpath(p, CORE), os.path.getsize(p))
    if not os.path.isdir(os.path.join(CORE, "pt")):
        print("WARNING: core/pt is missing - Psiphon and Tor routes will not work with this Aether archive.")


if __name__ == "__main__":
    sys.exit(main())

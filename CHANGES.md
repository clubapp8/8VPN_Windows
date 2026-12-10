# 8VPN Linux build (8.10)

New: the same app now builds for Linux (x86-64) - `.deb` and `.tar.gz` from `.github/workflows/linux.yml` (the Windows workflow is unchanged).

- `core.py`: platform layer. Core programs lose the `.exe` suffix on Linux (`EXE`), data folder is `~/.config/8VPN`,
  system proxy through GNOME `gsettings` / KDE `kwriteconfig` (backup + restore like the Windows registry code),
  autostart through `~/.config/autostart/8VPN.desktop`, default-route watch from `/proc/net/route`,
  keep-awake through `systemd-inhibit`, `child_env()` (PyInstaller's `LD_LIBRARY_PATH` must not reach the cores),
  leftover cleanup only touches programs from our own `core/` folder (never the user's own sing-box).
- TUN permission: `is_admin()` is true for root or when `sing-box` has `cap_net_admin` (file capability, set by the
  packages); otherwise `grant_tun_permission()` asks once through `pkexec setcap`. No restart of the app is needed.
- `main.py`: lock-file single instance, system font, window drag through `startSystemMove()` (Wayland), toggle logic for Linux.
- `tools/prepare_core.py`: `TARGET_OS=linux` (sing-box `.tar.gz`, no Wintun, ELF checks, `chmod +x`).
- `packaging/linux/`: `package.sh` (tar.gz + deb), `install.sh`, `uninstall.sh`, `8vpn.desktop`.
- `tools/test_linux.py`: default route, GNOME proxy set/restore (fake `gsettings`), autostart, capability parsing, process matching.
- i18n: Windows-only wording made neutral (autostart, keep awake, admin prompt, firewall); `split_hint` is `chrome, telegram`.

Windows paths are unchanged (every new branch sits behind `IS_LINUX`; `EXE` / `NO_WINDOW` keep their Windows values).

Not run on a real Linux desktop and the workflow has not run on GitHub: here only `py_compile`, `check_i18n.py`, `test_linux.py`,
the crypto/backup/usage tests (PyQt6 could not be installed) and `package.sh` (deb + tar.gz) were run. First thing to check on a real
machine: Aether / Psiphon build scripts with `linux amd64`, `sing-box` asset name, TUN start with the capability, tray icon on GNOME.

# 8VPN Windows 8.10 (matches Android 8.10)

- Firefox server: "Choose" now works. Tapping it without a saved location opens the location list first (before, the setting fell back to Auto at once). A location row is always shown under Auto / Fast / Choose (Home and Settings); picking a location switches the server to Choose by itself.
- Aether core: built from `clubapp8/8_Aether` (workflow + `prepare_core.py`); version **v2.8.8** shown in Settings > Core and in About (`core.AETHER_CORE_VERSION`).
- **SNI custom** switch under the options button on the home screen (Aether + MASQUE / MiM): on = custom names (default chatgpt.com), off = Auto. The SNI modes (Auto / Base / Custom) stay in Settings > Core.
- Network change: reconnect at once with a fresh scan and **clear the saved gateway + SNI** (`aether-lastconn*`, `aether-sni*`; WARP identity untouched). Also cleared when the network changes while still connecting, and when a session starts on a different network than the previous one (`net_state.json`).
- Version 8.10 in `core.py`, workflow, installer.

Not run on real Windows. Check: `python tools/check_i18n.py` OK, `py_compile` OK.

# Fix: Firefox VPN says "Connected" but the data barely moves

## Problem (from the logs)
Firefox VPN connected to Mozilla (`p.m1.fastly-masque.net:2499`) and the app showed *Connected*,
but the speed test gave 4-6 KB/s (MASQUE: ~200-340 KB/s on the same PC). The speed test reads the
fxcore SOCKS port directly, so the TUN is not the cause: the direct path to Mozilla is throttled
after the handshake. The Aether fallback only started when Mozilla could not be reached at all.

## Change
`core.py`
- New `Controller._fx_flows()`: downloads up to 300 KB through fxcore's SOCKS port (twice at most).
  Below `FX_MIN_BPS` (20 KB/s) or no answer = throttled.
- `_launch_core()`: after a successful direct Firefox start, if `fx_fallback` is on and Aether exists,
  run that check. If throttled, log it and continue through Aether (same chained path as before).
  With fallback off, nothing changes.

`tools/test_fx_chain.py`
- Throughput probe stubbed in the old cases; new cases: throttled -> chained, throttled + fallback off -> stays direct.

## How to apply
Copy the two files over the same paths in the repo, commit, let the workflow build.
Tests (need PyQt6): `python tools/test_fx_chain.py`, `python tools/test_fxcore.py`, `python tools/test_fx_wait.py` -> all OK.
Not tested on real Windows with a real fxcore.exe.

## SNI default
`core.py` DEFAULTS: `sni_mode` is now `auto` (was `custom` = chatgpt.com). Existing installs keep the value
saved in their settings file: pick "Auto" under SNI in the app once.

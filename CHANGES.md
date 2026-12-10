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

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

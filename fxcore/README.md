# fxcore (Windows)

Headless runner for the Firefox VPN core. Same `main.go` and `extra-roots.pem` as the Android repo
(`fxcore/` there); do not edit them here without changing Android too.

The GitHub workflow (`fxcore` job) checks out `armanlife/arman-vpn-client` at a pinned commit, copies
these two files into its `core/cmd/fxcore/` folder (the core keeps its packages under `internal/`)
and cross-builds `fxcore.exe` (`GOOS=windows GOARCH=amd64 CGO_ENABLED=0`). `tools/prepare_core.py`
then copies it into `core/` next to `aether.exe` and `sing-box.exe`.

Command line (same as Android):

```
fxcore.exe -data-dir %APPDATA%\8VPN\firefox -listen 127.0.0.1:1819 -country fastest -transport h2
```

It prints `FXCORE_READY <host:port>` on stdout when its private API is up. The API needs the token in
`<data-dir>\local-api.token` (header `X-Local-Token`). It stops on Ctrl+C / SIGTERM or when its stdin
closes. `useAndroidRoots` returns at once on Windows (no `/system/etc/security/cacerts`), so Go uses the
Windows certificate store; `extra-roots.pem` is still embedded (kept for parity).

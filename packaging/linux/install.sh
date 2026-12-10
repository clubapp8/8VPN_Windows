#!/usr/bin/env bash
# Installs 8 VPN to /opt/8VPN (needs root; it asks through sudo).
#   ./install.sh            install / update
# Remove with: sudo /opt/8VPN/uninstall.sh
set -euo pipefail

if [ "$(id -u)" != 0 ]; then exec sudo "$0" "$@"; fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX=/opt/8VPN

pkill -x 8VPN 2>/dev/null || true
rm -rf "$PREFIX"
mkdir -p "$PREFIX"
cp -a "$HERE/." "$PREFIX/"
chmod 755 "$PREFIX/8VPN" "$PREFIX"/core/* "$PREFIX"/core/pt/* 2>/dev/null || true

# sing-box needs cap_net_admin to create the TUN adapter; with it the app itself runs as the normal user.
if command -v setcap >/dev/null 2>&1; then
  setcap cap_net_admin,cap_net_raw,cap_net_bind_service+ep "$PREFIX/core/sing-box" \
    || echo "warning: setcap failed - VPN mode will ask for permission the first time instead"
else
  echo "note: setcap (package libcap2-bin) is not installed - VPN mode will ask for permission the first time (needs polkit)"
fi

ln -sf "$PREFIX/8VPN" /usr/local/bin/8vpn
install -Dm644 "$PREFIX/8vpn.png" /usr/share/icons/hicolor/256x256/apps/8vpn.png
install -Dm644 "$PREFIX/8vpn.desktop" /usr/share/applications/8vpn.desktop
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q /usr/share/icons/hicolor || true

echo "8 VPN installed. Start it from the application menu or run: 8vpn"

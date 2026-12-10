#!/usr/bin/env bash
set -euo pipefail
if [ "$(id -u)" != 0 ]; then exec sudo "$0" "$@"; fi
pkill -x 8VPN 2>/dev/null || true
rm -f /usr/local/bin/8vpn /usr/share/applications/8vpn.desktop /usr/share/icons/hicolor/256x256/apps/8vpn.png
rm -rf /opt/8VPN
echo "8 VPN removed. Your settings stay in ~/.config/8VPN (delete that folder to remove them too)."

#!/usr/bin/env bash
# Builds the Linux release files from the PyInstaller folder.
#   package.sh <dist/8VPN folder> <version> <output folder>
# Output: 8VPN-Linux-x64.tar.gz and 8vpn_<version>_amd64.deb
set -euo pipefail

DIST="$(cd "$1" && pwd)"; VERSION="$2"; OUT="$3"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

# ---- the folder that goes into both packages
APP="$WORK/8VPN"
cp -a "$DIST" "$APP"
cp "$REPO/assets/icon.png" "$APP/8vpn.png"
cp "$REPO/packaging/linux/8vpn.desktop" "$REPO/packaging/linux/install.sh" "$REPO/packaging/linux/uninstall.sh" "$APP/"
cp "$REPO/README.md" "$REPO/LICENSE" "$APP/"
chmod 755 "$APP/install.sh" "$APP/uninstall.sh"

# ---- tar.gz (extract, then ./install.sh - or just run ./8VPN)
tar -C "$WORK" -czf "$OUT/8VPN-Linux-x64.tar.gz" 8VPN

# ---- .deb
PKG="$WORK/deb"
mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps"
cp -a "$APP" "$PKG/opt/8VPN"
rm -f "$PKG/opt/8VPN/install.sh" "$PKG/opt/8VPN/uninstall.sh"
ln -s /opt/8VPN/8VPN "$PKG/usr/bin/8vpn"
cp "$REPO/packaging/linux/8vpn.desktop" "$PKG/usr/share/applications/8vpn.desktop"
cp "$REPO/assets/icon.png" "$PKG/usr/share/icons/hicolor/256x256/apps/8vpn.png"
find "$PKG/opt" -type d -exec chmod 755 {} +
SIZE=$(du -sk "$PKG/opt" | cut -f1)

cat > "$PKG/DEBIAN/control" <<CTL
Package: 8vpn
Version: $VERSION
Section: net
Priority: optional
Architecture: amd64
Installed-Size: $SIZE
Maintainer: Clubapp8 <noreply@users.noreply.github.com>
Homepage: https://github.com/clubapp8/8VPN_Windows
Depends: libc6 (>= 2.31)
Recommends: libcap2-bin, pkexec | policykit-1, libxcb-cursor0, libxkbcommon-x11-0, libegl1, libgl1
Description: 8 VPN - Aether, Psiphon, Tor and Firefox VPN client
 Routes the whole computer (TUN mode) or only the system proxy through
 Aether, Psiphon, Tor or Mozilla's Firefox VPN servers.
CTL
cat > "$PKG/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
# sing-box needs cap_net_admin to create the TUN adapter; the app itself then runs as the normal user.
if command -v setcap >/dev/null 2>&1; then
  setcap cap_net_admin,cap_net_raw,cap_net_bind_service+ep /opt/8VPN/core/sing-box || true
fi
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
exit 0
POST
cat > "$PKG/DEBIAN/prerm" <<'PRE'
#!/bin/sh
set -e
pkill -x 8VPN 2>/dev/null || true
exit 0
PRE
chmod 755 "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/prerm"
dpkg-deb --root-owner-group --build "$PKG" "$OUT/8vpn_${VERSION}_amd64.deb"

ls -l "$OUT"

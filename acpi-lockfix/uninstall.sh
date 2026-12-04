#!/usr/bin/env bash
# Cleanly remove hp-840g10-acpi-lockfix from DKMS, initramfs, and modules-load.d.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run with sudo: sudo $0" >&2
  exit 1
fi

PKG="hp-840g10-acpi-lockfix"
VER="1.0.0"
MOD="hp_840g10_acpi_lockfix"

if dkms status "${PKG}/${VER}" | grep -q "$PKG"; then
  dkms remove "${PKG}/${VER}" --all
fi
rm -rf "/usr/src/${PKG}-${VER}" "/etc/modules-load.d/${PKG}.conf" /usr/local/bin/acpi-lockfix-check
sed -i "/^${MOD}$/d" /etc/initramfs-tools/modules
update-initramfs -u -k "$(uname -r)"
echo "Removed ${PKG}/${VER}. Reboot to return to stock HP firmware locking."

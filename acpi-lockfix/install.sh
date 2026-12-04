#!/usr/bin/env bash
# Install hp-840g10-acpi-lockfix via DKMS and include it in early initramfs.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run with sudo: sudo $0" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG="hp-840g10-acpi-lockfix"
VER="1.0.0"
MOD="hp_840g10_acpi_lockfix"
DKMS_DIR="/usr/src/${PKG}-${VER}"

rm -rf "$DKMS_DIR"
mkdir -p "$DKMS_DIR"
cp "$SCRIPT_DIR/aml_lockfix_core.h" \
   "$SCRIPT_DIR/hp_840g10_acpi_lockfix.c" \
   "$SCRIPT_DIR/Makefile" \
   "$SCRIPT_DIR/dkms.conf" \
   "$DKMS_DIR/"

if dkms status "${PKG}/${VER}" | grep -q "$PKG"; then
  dkms remove "${PKG}/${VER}" --all
fi
dkms add -m "$PKG" -v "$VER"

for kdir in /lib/modules/*/build; do
  [ -d "$kdir" ] || continue
  kver="$(basename "$(dirname "$kdir")")"
  dkms build -m "$PKG" -v "$VER" -k "$kver"
  dkms install -m "$PKG" -v "$VER" -k "$kver"
done

if ! grep -qx "$MOD" /etc/initramfs-tools/modules; then
  printf '\n# Fix HP EliteBook 840 G10 ACPI ECMX/GBAP/GFVE/EC19 deadlocks at early boot\n%s\n' "$MOD" >> /etc/initramfs-tools/modules
fi
printf '# Fix HP EliteBook 840 G10 ACPI ECMX/GBAP/GFVE/EC19 deadlocks\n%s\n' "$MOD" > "/etc/modules-load.d/${PKG}.conf"

update-initramfs -u -k "$(uname -r)"
ln -sf "$(dirname "$SCRIPT_DIR")/scripts/acpi-lockfix-check" /usr/local/bin/acpi-lockfix-check

echo "Installed ${PKG}/${VER}. Reboot once to activate the GBAP/GFVE/EC19 fix, then verify with: sudo acpi-lockfix-check --deep"

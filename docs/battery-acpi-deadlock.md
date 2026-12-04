# HP EliteBook 840 G10 ACPI Charging / Thermal Deadlock Fix

## Problem

On this HP EliteBook 840 G10 (`board_name = 8B41`, BIOS `V70 Ver. 01.11.00`, EC `81.69`), the battery icon freezes on a stale charging state, battery percentage stops updating, `upowerd` and `thermald` hang in `D` state, load average climbs past 150, and lid-close suspend stops working until reboot. Kernel logs show this exact deadlock hit in 4 of 7 recent boots (Nov 12, Nov 26, Dec 1, Dec 4, 2026).

HP's newer BIOS (`V70 Ver. 01.13.01`) leaves the affected AML methods byte-identical.

## Root cause (verified across all 30 ACPI tables: DSDT + SSDT1..29)

A full lock-graph audit of all 124,886 lines of decompiled AML (18 declared mutexes, 1,491 `Serialized` methods, 97 ACPICA auto-serialized methods) found **one** reachable strongly connected component around `\_SB.PC00.LPCB.EC0.ECMX`, containing three AB-BA `Serialized`-method vs `Mutex` cycles:

1. **`\_SB.PC00.LPCB.EC0.GBAP` <-> `ECMX` (the live crasher).** `GBAP` (`DSDT.dsl:35465`) is declared `Serialized`, so ACPICA acquires `GBAP`'s implicit method mutex before executing it; inside `GBAP`, when `(GACP & 0x02)` is set, it runs `Acquire (ECMX, 0xFFFF)`. Meanwhile `_Q08` (`36507`), `_Q09` (`36557`), and `\_SB.IETM.ODVP` (`SSDT14.dsl:627`) acquire `ECMX` first and then call `GBAP()`. When an EC battery event (`_Q08`/`_Q09`) overlaps with a battery notification (`kacpi_notify -> _BIX -> BTIX -> BSTA -> GBAP`) or status read (`_BST`), the two threads deadlock permanently. Every other caller of `ECMX` (all 98 methods: AC, battery, thermal zones, DPTF sensors, UCSI Type-C, suspend `_PTS`) then piles up in `D` state.
2. **`\_TZ.GFVE` <-> `ECMX` (second reachable cycle).** `\_TZ.GFVE` (`DSDT.dsl:40030`) is `Serialized` and acquires `ECMX`, while `\_SB.WMIV.GTMD` (`5580 -> 5614/5648`) holds `ECMX` and calls `GFVE`, and `\_TZ.WQBI` / `WMIV.GTMS` call `GFVE` without `ECMX`.
3. **`\_SB.PC00.LPCB.EC0.EC19` <-> `ECMX` (latent cycle).** `EC19` (`DSDT.dsl:37110`) is `Serialized` and acquires `ECMX`, while `BTST` (`35800`) and `GBTI` (`35917`) call `EC19` while holding `ECMX`.

None of `GBAP`, `GFVE`, or `EC19` creates any named ACPI object (`Name`, `Create*Field`, `OperationRegion`, `Field`, etc.), so marking all three `NotSerialized` cannot trigger `AE_ALREADY_EXISTS` or ACPICA auto-serialization, and breaks 100% of the `ECMX` lock cycles across the entire firmware.

Note: `acpi_osi="Windows 2020"` in `/proc/cmdline` is a no-op on this firmware (the DSDT only queries up to `"Windows 2017"` and does not gate any EC or battery locking on `_OSI`).

## Fix (`hp-840g10-acpi-lockfix` DKMS module)

Instead of copying and caching the entire 338 KB DSDT (and its UEFI-patched physical RAM addresses) in `/boot/efi`, [`acpi-lockfix/`](../acpi-lockfix/) installs a small DKMS kernel module that runs in early initramfs at boot (before `upowerd`, `thermald`, or userspace start):

1. Verifies DMI (`HP` + board `8B41`) and reads the **live** firmware DSDT via `acpi_get_table("DSDT", 0, ...)`.
2. Locates each of the three methods uniquely, verifies expected arg count and `sync_level == 0`, verifies the AML body acquires `ECMX`, and walks every AML opcode fail-closed to verify zero named-object-creating opcodes exist.
3. Builds a minimal ~150-200 byte in-memory SSDT containing only that single method with bit `0x08` (`Serialized`) cleared and installs it via Linux's official exported `acpi_install_method()`.
4. Exposes read-only status at `/sys/kernel/hp_840g10_acpi_lockfix/status` and logs every step to `dmesg`.

Because it patches dynamically from the live DSDT in RAM on every boot:
- Zero `/boot/efi` or `systemd-boot` modifications.
- Safe across HP BIOS updates (no stale DSDT NVS addresses, no auto-reboots; auto-skips any method HP later fixes to `NotSerialized`).
- Rebuilds automatically on kernel updates via DKMS + `initramfs-tools` + `zz-kernelstub`.

## Verification & diagnostics

```bash
# Quick status check (no sudo needed):
acpi-lockfix-check

# Verify live ACPICA Info Flags == 00 and Mutex == 0 on all 3 methods + kernel log:
sudo acpi-lockfix-check --deep

# Post-reboot 10s multi-threaded battery/AC/thermal stress test:
sudo acpi-lockfix-check --stress

# Read real battery % straight from EC (read-only ec_sys, independent of ACPI):
sudo acpi-lockfix-check --ec-battery
```

## Rollback

```bash
sudo dkms remove hp-840g10-acpi-lockfix/1.0.0 --all
sudo rm -rf /usr/src/hp-840g10-acpi-lockfix-1.0.0 /etc/modules-load.d/hp-840g10-acpi-lockfix.conf
sudo sed -i '/^hp_840g10_acpi_lockfix$/d' /etc/initramfs-tools/modules
sudo update-initramfs -u -k all
```

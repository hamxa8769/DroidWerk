# Feature research: where DroidWerk goes next

_Last updated: 2026-12-25._

This document surveys what the established mobile-servicing tools do, separates the
**legitimate repair** half from the part DroidWerk will never build, and proposes a
prioritised set of high-end features that fit DroidWerk's safety-first, read-only-first design.

It is a planning note, not a commitment. Each item still goes through the normal
phase-by-phase workflow in [ROADMAP.md](ROADMAP.md): plan, build, test, document, review.

## Method and sources

Most "download" results for commercial tools are cracked-software blogs and Telegram
channels — a common malware vector and not vendor documentation — so they were **not** relied
on. The technical claims below are grounded in official sources:

- Android fastbootd / userspace fastboot and dynamic partitions —
  <https://source.android.com/docs/core/architecture/bootloader/fastbootd>
- OTA for A/B devices with dynamic partitions —
  <https://source.android.com/docs/core/ota/dynamic_partitions/ab_launch>
- AOSP `fastboot` README (super-partition flashing) —
  <https://android.googlesource.com/platform/system/core/+/HEAD/fastboot/README.md>
- `dumpsys` — <https://developer.android.com/tools/dumpsys>
- Reading bug reports — <https://source.android.com/docs/setup/read-bug-reports>
- scrcpy (screen mirroring, Apache-2.0) — <https://github.com/Genymobile/scrcpy>

Commercial-tool feature context (third party, used only for the shape of the market):
<https://www.imobie.com/unlock-phone/unlocktool-technician-review.htm>

## The market, split in two

Tools such as UnlockTool, Chimera, Hydra, Z3X and EFT advertise two very different kinds of
feature:

1. **Legitimate repair** — firmware read / write / dump, backup and restore, "get info",
   flashing, and per-chipset programmers (Qualcomm, MediaTek, Unisoc, Exynos). This is the
   half DroidWerk follows.
2. **Protection defeat** — FRP / Google / Mi / Samsung account removal, screen-lock removal,
   IMEI write, network/carrier unlock, and chipset auth-bypass / BROM exploits. This is where
   much of their revenue sits, and it is exactly what DroidWerk will **never** build (see
   [SAFETY.md](SAFETY.md)). An FRP-bypass routine runs identically on a stolen phone; "it is my
   own device" does not change what the tool does, so the tool is not built.

DroidWerk's goal is to be a professional **owner-authorised repair** tool: identification,
diagnostics, official firmware, and safe recovery.

## High-end features worth adding

Ordered by value-to-risk. The highest rows are "pro tool" features that carry **no** flashing
risk, which makes them the best next step after the current firmware work.

### A. Live device interaction

| Feature | What it is | Fit / risk |
| --- | --- | --- |
| Screen mirror + control (scrcpy) | Mirror and control the phone from the PC; screenshot and record | High value. Apache-2.0, can be bundled. View-only by default; great for diagnostics and demos |
| Logcat viewer | Live `adb logcat` with filters, save to file | High value. The real way to diagnose boot loops and crashes |
| Bug-report capture + parse | `adb bugreport`, surface ANRs and battery stats | High value. Deepens the existing report generator |
| File manager (ADB) | Browse `/sdcard`, push/pull | Medium. Lets the user copy personal files off before a flash |
| App manager | List packages, pull APKs, uninstall/clear **user** apps | Medium. User apps only, reversible disable — never force-remove system packages |

### B. Deeper diagnostics (module already exists)

- **Battery health** — `dumpsys battery` and `batterystats`: voltage, temperature, health and,
  where the device exposes them, charge cycles. High value.
- **Storage / partition usage**, and eMMC/UFS life where exposed. Medium.
- **Modem / network** — signal, baseband, SIM state (partly present today). Medium.
- **Automated health score** — a single device-health number with the findings behind it.
  High value and good portfolio material.

### C. Firmware and flashing (the Phase 7 core — official Android methods only)

- **OTA sideload** (`adb sideload`) for locked devices — **no data loss**. High value.
- **Guided fastboot flashing** with **A/B slot** awareness and **fastbootd** for dynamic/super
  partitions, plus vbmeta handling. This is the AOSP-documented path. High value, handled
  carefully, behind the 10-step safety workflow and automatic backup.
- **payload.bin extractor** — pull individual partition images out of a full OTA. Medium.
- **GSI / Treble flashing** — enthusiast feature. Medium.
- **Partition backup via fastboot** (boot, vbmeta) on an unlocked bootloader — for recovery.
  Medium.
- **Driver helper** — links to Google's USB driver and OEM drivers (never a silent system-level
  driver install). Medium.

### D. Platform and UX (portfolio polish)

- **Multi-language UI** (English + Urdu). Medium.
- **Device database** — model → specs, known issues, official firmware link. This is how
  breadth of "model support" grows honestly. Medium.
- **PDF / shareable reports**, operation queue / batch runs, per-plugin updates. Low–medium.

## What "model support" really means

The breadth that commercial tools advertise comes from per-chipset **loaders**: Qualcomm
EDL/Firehose, MediaTek preloader/DA, Unisoc, and Exynos download modes. Two facts shape how
DroidWerk should treat them:

- Firehose and DA loaders are often **OEM-signed, device-specific binaries**. Using them to
  unbrick a dead or locked phone is a legitimate repair, **but** the same loaders are the
  foundation of auth-bypass, and redistributing them is itself the grey/illegal zone.
- Therefore DroidWerk should **not ship these loaders**, and should keep EDL/MTK flows
  **guided/manual** — usable only when the owner already has their own device's official
  loader.

So DroidWerk's model breadth grows in three honest layers:

1. **Identification** — already wide (from device properties); keep widening.
2. **Guided official recovery** per brand — Samsung Smart Switch, Xiaomi Mi Flash, Motorola
   Rescue, and so on.
3. **Deep flashing** — **fastboot-based first** (Pixel, then other devices that allow fastboot
   flashing). EDL/MTK stay guided.

## Never implemented

FRP / Google / Mi / Samsung account bypass, screen-lock removal, IMEI generation or writing,
network/carrier unlock, and MediaTek/Qualcomm auth-bypass or BROM exploits. These defeat
anti-theft and identity protections or are outright illegal (IMEI changes are a criminal
offence in Pakistan and many other countries, regardless of who owns the device). DroidWerk
points to the legitimate alternative — official account recovery and ownership verification —
which it already ships.

## Suggested order

1. **Finish Phase 7 C/D** — firmware auto-download (Pixel factory / full OTA first) and the
   guided flash with an automatic safety backup. Already in progress.
2. **"Live Device" phase** — scrcpy mirror + logcat viewer + battery health. High-end features
   with **zero flashing risk**; the best value next.
3. **OTA sideload + fastbootd / A-B guided flash** — on top of Phase 7.
4. **Device database + multi-language UI** — portfolio polish.

The single highest value-to-risk step after the current firmware work is the **Live Device**
phase: it looks and feels high-end while staying completely safe for the device.

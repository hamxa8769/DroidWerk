# Roadmap

Each phase ends with passing tests, updated documentation and a review before the next begins.

## ✅ Phase 1: Foundation (v0.1.0)

- [x] Project structure, tooling (ruff, mypy, pytest), CI on Windows
- [x] Brand identity: logo, wordmark, palette, icon exports
- [x] PySide6 main window with dark "workshop console" theme and nine-section navigation
- [x] SQLite database with versioned migrations and repositories
- [x] Structured JSON logging with serial and IMEI redaction
- [x] USB discovery via Windows Plug and Play, vendor/mode/driver hints
- [x] Connection monitor and repair-history recording
- [x] Settings persistence, dry-run safety mode
- [x] Unit tests with mock devices, offscreen UI tests

## ✅ Phase 2: Android communication (v0.2.0)

- [x] Locate and validate Google SDK Platform-Tools (`adb`, `fastboot`), with version checks
- [x] `adb devices -l` and authorised-device handling (unauthorised, offline, recovery, no-permissions)
- [x] Read-only properties: model, Android version, build, security patch, chipset (allow-listed)
- [x] `fastboot devices` / `getvar all` read-only identification
- [x] Match USB sightings to ADB/Fastboot serials, upgrading hints to confirmed facts
- [x] Settings: platform-tools folder with Browse / Detect
- [ ] Verified on a real phone (needs platform-tools on the test machine)

## ✅ Phase 3: Firmware management (v0.3.0)

- [x] Import packages into `data/firmware/<manufacturer>/<model>/` (single pass copy + hash)
- [x] Streaming SHA-256 with progress and cancellation; user, sidecar and Odin MD5 references
- [x] Metadata extraction: Google factory images, AOSP OTA, Samsung Odin (documented formats only)
- [x] Compatibility checks that reject model mismatches, plus downgrade and data-loss warnings
- [x] Re-verification and safe removal (only inside the library folder)

## ✅ Phase 4: Diagnostics and recovery (v0.4.0)

- [x] Operation manager implementing the 10-step safety sequence, with dry-run and cancellation
- [x] Reboot operations (system, recovery, bootloader, fastbootd) verified on the device
- [x] Factory-image / OTA sideload plans (dry-run only until verified on hardware)
- [x] Boot diagnostics: bootloop, recovery mode, fastboot mode, boot completion, verified-boot state
- [x] Connection diagnostics: drivers, cables, authorisation, low-level chipset modes
- [x] Read-only modem/baseband and SIM status (IMEI never read)
- [x] Official recovery guidance per brand; Google/manufacturer account and screen-lock guidance
- [x] Diagnostic reports (JSON + HTML) with recommendations

## ✅ Phase 5: Plugins (v0.5.0)

- [x] Plugin manager: discovery, metadata validation, version registry, failure isolation
- [x] Manufacturer plugins: Google (incl. firmware plans), Samsung, Xiaomi, Motorola, OnePlus, OPPO/realme, vivo, Tecno/Infinix
- [x] Chipset engines (Qualcomm, MediaTek, Samsung Exynos, Unisoc), each with its own rules
- [x] Plugin contract test framework and authoring guide (docs/PLUGINS.md)
- [x] Plugin Manager and Manufacturer Tools pages

## ✅ Phase 6: Polish (v0.6.0)

- [x] Operation history with CSV export
- [x] Firmware catalogue search
- [x] Workspace backup management (create, verify, delete, restore on next start)
- [x] Automated diagnostic recommendations on the dashboard
- [x] Windows package (PyInstaller) and release workflow
- [x] Keyboard shortcuts (Ctrl+R, Ctrl+1…9)

## ✅ v0.7: In-app updates

- [x] GitHub Releases update check, verified download, side-by-side install and restart
- [x] Release workflow attaches the Windows zip and its SHA-256

## 🧭 Phase 7: Guided firmware workflow (in progress)

- [x] One active device shared by every page, with a top-bar picker when several are connected (v0.8.0)
- [x] One-click install of Google's official platform-tools, verified against Google's published checksum (v0.8.0)
- [x] iOS device support (read-only): identity + battery via libimobiledevice; never Activation Lock bypass (v0.9.0)
- [x] Android battery health (status, health, temperature, voltage) from `dumpsys battery` (v0.9.0)
- [x] Live Device page: scrcpy screen mirror and a live logcat viewer, both read-only (v0.10.0)
- [x] Find and download official Pixel firmware (factory / full OTA), terms-gated, SHA-256 verified (v0.11.0)
- [ ] Extend guided firmware download beyond Pixel where an official source exists
- [x] Guided flash workflow: data-loss outcome, downgrade and battery guards, typed confirmation (v0.12.0)
- [x] Automatic pre-flash safety backup (restore point + matching restore image check) (v0.12.0)
- [ ] Enable live OTA sideload / factory-image flashing — only after real-hardware verification
- [ ] Verified on a real phone (needs platform-tools on the test machine)

## v1.0: Production readiness for the supported scope

- [ ] Verify ADB identification, reboot operations and diagnostics on real phones (at least one per plugin brand)
- [ ] Record tested models in each plugin's `tested_models`
- [ ] Enable live OTA sideload / factory-image flashing only after hardware verification
- [ ] Code signing for the Windows package

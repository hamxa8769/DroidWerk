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

## Phase 4: Diagnostics and recovery

- [ ] Operation manager implementing the 10-step safety sequence, with dry-run and cancellation
- [ ] Boot diagnostics: bootloop, recovery mode, fastboot mode, update failures
- [ ] Read-only modem/baseband status
- [ ] Official recovery guidance: Google account recovery, manufacturer reset procedures
- [ ] Diagnostic report generation (JSON + HTML)

## Phase 5: Plugins

- [ ] Plugin manager: discovery, metadata validation, version registry, failure isolation
- [ ] First manufacturer plugin with full tests
- [ ] Chipset engines (Qualcomm, MediaTek, Samsung, Unisoc), each with its own rules

## Phase 6: Polish

- [ ] Firmware catalogue, backup management, automated recommendations
- [ ] Installer (PyInstaller / MSIX), auto-update check
- [ ] Accessibility and keyboard-navigation pass

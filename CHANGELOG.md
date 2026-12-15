# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.0] - 2026-12-16

### Added
- Firmware library service: import with single-pass copy and SHA-256, cancellation, duplicate detection, re-verification and safe removal.
- Integrity references: pasted SHA-256, `.sha256` sidecar files, Samsung Odin `.tar.md5` embedded MD5. Mismatching packages are rejected and never stored.
- Read-only metadata parsers for Google factory images (`android-info.txt`), AOSP OTA packages (`META-INF/com/android/metadata`) and Samsung Odin component names.
- Compatibility report: device codename, manufacturer, downgrade detection (build timestamp or security patch) and data-loss warnings. Unknown is never treated as compatible.
- Firmware Manager page with import dialog (source and authorised-source attestation required), progress bar, cancel, compatibility card, re-verify and remove.
- Device identity now includes build timestamp, boot completion, verified-boot state and modem status properties.
- `CancelToken` / `ProgressRunner` for cancellable background tasks.
- 34 new tests (167 total).

## [0.2.0] - 2026-12-16

### Added
- Platform-tools locator: Settings folder, `data/platform-tools`, `ANDROID_HOME`, `ANDROID_SDK_ROOT`, Android Studio SDK and `PATH`, each validated with a version check.
- Read-only `AdbManager` (`devices -l`, `shell getprop`) with an identity-property allow-list and per-state guidance.
- Read-only `FastbootManager` (`devices`, `getvar all`) with a variable allow-list.
- `AndroidService`: per-connection caching, retry on failed reads and glitch-tolerant polling.
- Device Manager: Android devices table (state, Android version, security patch, chipset), details card and platform-tools badge.
- Dashboard shows the confirmed model, manufacturer, chipset and Android version.
- Settings: platform-tools folder with Browse and Detect.
- Repair history records confirmed identities and avoids duplicating USB hint rows.
- `--demo` mode now simulates adb and fastboot output (Demo Phone X1, unauthorised device, fastboot device).
- 57 new tests (133 total).

### Changed
- Shared `app.communication.process.run_command` runner for PowerShell, adb and fastboot.
- Device serials are validated against adb's character set before any command runs.

## [0.1.0] - 2026-12-16

### Added
- Phase 1 foundation: project structure, tooling, CI.
- DroidWerk brand identity (logo, wordmark, palette, ICO/PNG exports).
- PySide6 main window with dark workshop-console theme, live device hero, console and nine-section navigation.
- Windows Plug and Play USB discovery with Android vendor, mode and driver-state hints.
- Connection monitor that tolerates transient scan failures.
- SQLite schema v1 with migrations and repositories for devices, firmware, operations, diagnostics, plugins and settings.
- Structured JSON-lines logging with automatic serial and IMEI redaction.
- Repair history, settings persistence, dry-run safety mode (locked on).
- `DevicePlugin` interface for Phase 5 plugins.
- `--demo` mode with clearly labelled simulated devices.
- Test suite: 76 tests (mock devices, database failures, offscreen UI).

# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.13.0] - 2026-12-25

### Added
- **iOS storage** (free / total) shown in the Device Manager iOS section, read via
  `ideviceinfo -q com.apple.disk_usage` (read-only).
- **iOS backup** (3uTools/iTunes-style): a "Back up iPhone…" button runs
  `idevicebackup2 backup --full` to a folder you choose. It **reads data off the device only**
  and changes nothing on it. Enabled when libimobiledevice's `idevicebackup2` is installed.

## [0.12.1] - 2026-12-25

### Fixed
- **Download official tools** no longer fails with "Could not read the Google package list: no
  element found". The platform-tools manifest (~450 KB) was being fetched through a small-body
  helper capped at 64 KB, so the XML was truncated and could not be parsed. The manifest is now
  read in full (`app/core/tools_installer.py`).

## [0.12.0] - 2026-12-25

### Added
- **Automatic pre-flash safety backup (restore point)** (`app/recovery/restore_point.py`).
  Before a flash plan is confirmed, DroidWerk records the device's exact current build
  (fingerprint, build id, bootloader, slot) to a JSON restore point — no serial kept — and
  checks whether the matching restore image for that build is already in the firmware library.
- **Typed confirmation for flash plans.** The confirmation dialog now requires typing the
  device model, and shows the safety-backup status, in addition to the existing data-loss
  warning, battery and ownership/backup checks.

### Notes
- Live flashing remains **disabled** (dry-run plans only) until it is verified on real
  hardware, per the roadmap. This change makes the guided workflow and safety backup ready for
  that step. A full partition backup still needs root or an unlocked bootloader, which
  DroidWerk does not do; the restore point plus a matching factory image is the safe stand-in.

## [0.11.0] - 2026-12-25

### Added
- **Official Pixel firmware download** (`app/firmware/pixel_catalog.py`). For a connected Pixel,
  DroidWerk reads Google's factory-image and full-OTA pages, lists the builds for that device,
  and — after the user accepts Google's Terms and Conditions in the dialog — downloads the
  chosen build straight from `dl.google.com`, verifies it against the SHA-256 Google publishes,
  and adds it to the firmware library. **Finds and downloads only; nothing is flashed.** A
  "Pixel firmware…" button on the Firmware Manager page is enabled when the active device is a
  Google Pixel.

### Notes
- Only Google's own URLs are contacted; no device or user data is sent. The terms-acceptance
  cookie is sent only after the user ticks "I accept".

## [0.10.0] - 2026-12-25

### Added
- **Live Device page.** A new page with two read-only live tools for the active device:
  - **Screen mirror** via scrcpy (`app/communication/scrcpy_manager.py`): DroidWerk locates the
    scrcpy executable and launches it for the device, with view-only, screen-off and record
    options. scrcpy is not bundled; it is used over the already-authorised ADB channel.
  - **Live logcat viewer** (`app/communication/logcat.py`): streams `adb logcat -v threadtime`
    on a background thread, parses each line, and filters live by level and text, with save to
    file. Reading only; the process is injected so tests never touch adb.

## [0.9.0] - 2026-12-25

### Added
- **iOS device support (read-only).** DroidWerk now detects Apple devices on the USB bus and,
  through the libimobiledevice tools, reads their identity (name, model, iOS version, build,
  CPU) and battery level — all read-only (`app/communication/ios_manager.py`). iPhones/iPads
  appear in a new "Apple devices · iOS" section of Device Manager and in repair history. The UDID
  and serial are redacted in logs. Activation Lock / passcode / iCloud bypass are **never**
  implemented (see SAFETY.md).
- **Battery health** on Android: `dumpsys battery` is parsed for status, health, temperature,
  voltage and technology, with an "is concerning" flag for overheating or failing batteries
  (`BatteryHealth` in `app/communication/adb_manager.py`).

### Changed
- `build_context` accepts an injectable `apple_service`; demo mode ships a simulated iPhone.

## [0.8.0] - 2026-12-17

### Added
- One shared **active device**: a top-bar picker lists every connected phone, auto-selects it
  when only one is present, and the Dashboard, Firmware, Flash & Recovery and Manufacturer
  Tools pages all follow the same selection (`app/ui/active_device.py`).
- **Download official tools** in Settings: fetches Google's Android SDK Platform-Tools straight
  from `dl.google.com`, verifies the size and the SHA-1 published in Google's own package
  manifest, and installs them into `data/platform-tools` without touching PATH or any system
  setting (`app/core/tools_installer.py`). First step of the guided firmware workflow (Phase 7).

### Changed
- The repository is now public: update checks work without a GitHub token.
- Per-page device selectors were removed in favour of the single top-bar picker.

## [0.7.1] - 2026-12-16

### Fixed
- Updater: network time-outs and resets during a download or metadata read now produce a clear "Download interrupted" error instead of a raw exception, and truncated downloads are detected by the expected length. Found while verifying v0.7.0 against the live release.

## [0.7.0] - 2026-12-16

### Added
- In-app updater (`app/core/updater.py`): GitHub Releases check with semantic-version comparison and optional pre-releases, release notes, streamed download with progress and cancel, mandatory SHA-256 verification, safe extraction (no path traversal) into a side-by-side folder, and restart into the new version.
- Settings → Updates card, a top-bar "Update available" button and an optional background check on start-up.
- Optional `DROIDWERK_GITHUB_TOKEN` / `GITHUB_TOKEN` for private repositories: read per request, never stored or logged.
- The build script writes `DroidWerk-<version>-win64.zip.sha256`. The release workflow now runs on published releases and attaches both files.
- 20 new tests (272 total).

## [0.6.0] - 2026-12-16

### Added
- `BackupManager`: workspace backups (SQLite online-backup snapshot + reports) with a SHA-256 manifest, verification, safe deletion and restore scheduled for the next start (previous DB kept as `.pre-restore`).
- Settings → Workspace backups card, with guidance on official phone-data backups.
- Automatic diagnosis on every refresh: the Dashboard's Diagnostics card shows the worst severity and the top recommendation.
- Firmware library search, repair-history CSV export, keyboard shortcuts (Ctrl+R, Ctrl+1…9).
- Windows packaging (`tools/build_windows.py`, PyInstaller one-folder build plus zip) and a tag-triggered release workflow. The packaged app stores data in `%LOCALAPPDATA%\DroidWerk`.
- 12 new tests (252 total).

### Changed
- Plugins load from the bundled `plugins` package regardless of the data folder.

## [0.5.0] - 2026-12-16

### Added
- `PluginManager`: file-path isolated loading, metadata validation (name, semver, API version, kind), initialize/exception isolation, SQLite registry, enable/disable, safe `call()` and `matching()`.
- `ManufacturerPlugin` and `ChipsetPlugin` base classes; operations always run through `OperationManager`.
- 8 manufacturer plugins (Google, Samsung, Xiaomi, Motorola, OnePlus, OPPO/realme, vivo, Tecno/Infinix) with brand-appropriate operations and explained unsupported operations.
- 4 chipset engines (Qualcomm, MediaTek, Unisoc, Samsung Exynos) with service-mode guidance and explicit refusal of low-level operations.
- Plugin contract test framework (`tests/plugin_contract.py`) and authoring guide (`docs/PLUGINS.md`).
- Plugin Manager and Manufacturer Tools pages; Manufacturer Tools routes operations to Flash & Recovery.
- 31 new tests (240 total).

## [0.4.0] - 2026-12-16

### Added
- `OperationManager`: the 10-step safety workflow with preflight, confirmation, dry-run, cancellation, operation records and result verification.
- `RebootOperation` (system, recovery, bootloader, fastbootd) via `adb reboot` / `fastboot reboot`, verified by waiting for the device to reappear in the expected mode.
- `FactoryImageFlashPlan` and `OtaSideloadPlan`: verified-package, compatibility, downgrade, bootloader and attestation checks, with the official command sequence. Dry-run only.
- Diagnostics: connection (drivers, code 43 cables, authorisation, preloader/EDL), boot (bootloop monitor, recovery/fastboot, boot completion, verified boot), modem (baseband, SIM; IMEI never read).
- JSON + HTML report generator with redaction and de-duplicated recommendations.
- Official recovery guides for Google, Samsung, Xiaomi, Motorola, OnePlus, OPPO/realme, vivo, Tecno/Infinix and generic devices; FRP, screen-lock, manufacturer-account, lost-device and activation guidance.
- Ownership/backup/power attestations and an adb battery-level precheck.
- Diagnostics and Flash & Recovery pages; dry-run can now be turned off (with confirmation).
- 42 new tests (209 total).

### Changed
- adb/fastboot managers gained `reboot` (allow-listed targets) and `dumpsys battery`. The fastboot write-command guard test now allows only reboot.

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

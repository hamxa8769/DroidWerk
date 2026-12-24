<p align="center">
  <img src="assets/branding/png/wordmark.png" alt="DroidWerk: Android Service Suite" width="560">
</p>

<p align="center">
  <b>A modular, owner-authorised Android servicing and diagnostics suite for Windows.</b><br>
  Python · PySide6 · SQLite · plugin architecture
</p>

<p align="center">
  <img alt="Status" src="https://img.shields.io/badge/status-alpha%20·%20all%206%20phases-F59E0B">
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%2B-22D3EE">
  <img alt="UI" src="https://img.shields.io/badge/UI-PySide6%20(Qt%206)-22D3EE">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11-8B98AB">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-22C55E">
</p>

---

DroidWerk is a desktop workshop for repairing and diagnosing **Android devices you own**. It is
built like a professional servicing tool (a device bus monitor, firmware library, diagnostics
and per-brand plugins) but it only implements **documented, manufacturer-supported
workflows**. Every operation is designed to be verified, logged and reversible where possible.

> **Project status: v0.7, all six roadmap phases plus in-app updates.** Device identification over
> ADB/Fastboot, a verified firmware library, diagnostics with reports, a 10-step safety
> workflow, 12 isolated plugins, workspace backups and a Windows package. **Not yet verified
> on a real phone over ADB.** v1.0 follows real-hardware verification ([roadmap](docs/ROADMAP.md)).

![Dashboard](docs/screenshots/dashboard.png)

## Features

| Area | Status |
|---|---|
| Dark "workshop console" UI with live device hero, console and nine-section navigation | ✅ Done |
| USB discovery through Windows Plug and Play (read-only, no extra drivers) | ✅ Done |
| Android vendor detection (16 OEMs, 3 chipset makers) with mode and driver hints | ✅ Done (hints) |
| Missing-driver detection (Windows problem code 28) | ✅ Done |
| Connection monitor: arrivals and removals, glitch-tolerant | ✅ Done |
| SQLite database with versioned migrations (devices, firmware, operations, diagnostics, plugins, settings) | ✅ Done |
| Structured JSON-lines logging with automatic serial and IMEI redaction | ✅ Done |
| Repair history, settings persistence, dry-run safety mode (locked on) | ✅ Done |
| Platform-tools discovery (Settings folder, `ANDROID_HOME`, Android Studio SDK, `PATH`) with version check | ✅ Done |
| ADB identification: model, Android version, SDK, build, security patch, chipset | ✅ Done (read-only) |
| Authorisation states with guidance (unauthorized, offline, recovery, no permissions) | ✅ Done |
| Fastboot / fastbootd identification: product, bootloader version, lock state, slot | ✅ Done (read-only) |
| iOS identification: name, model, iOS version, build, CPU and battery via libimobiledevice | ✅ Done (read-only) |
| iOS storage and official backup (idevicebackup2) to a chosen folder | ✅ Done (reads device only) |
| Battery health: level, status, health, temperature, voltage from `dumpsys battery` | ✅ Done (read-only) |
| Live Device: scrcpy screen mirror (view-only / record) and a live logcat viewer with filters | ✅ Done (read-only) |
| Official Pixel firmware download: terms-gated, from `dl.google.com`, SHA-256 verified into the library | ✅ Done (download only) |
| USB sightings matched to ADB/Fastboot serials, confirmed history records | ✅ Done |
| Firmware library: single-pass copy + SHA-256, sidecar `.sha256` and Odin `.tar.md5` verification, cancellable | ✅ Done |
| Package metadata: Google factory images, AOSP OTA packages, Samsung Odin components | ✅ Done (read-only) |
| Compatibility report vs. connected device (codename, manufacturer, downgrade, data-loss warnings) | ✅ Done |
| 10-step operation workflow (identify → … → verify result) with dry-run, confirmation and cancellation | ✅ Done |
| Reboot to system / recovery / bootloader / fastbootd, verified by the device reappearing in that mode | ✅ Done |
| Factory-image and OTA-sideload plans with full checks (dry-run only until verified on hardware) | ✅ Done (plans) |
| Pre-flash safety backup (restore point + matching restore-image check) and typed confirmation | ✅ Done |
| Diagnostics: drivers, cables (code 43), authorisation, low-level modes, bootloop, verified boot, modem/SIM | ✅ Done |
| JSON + HTML diagnostic reports (redacted) and automated recommendations | ✅ Done |
| Official recovery guides per brand, plus Google/manufacturer account and screen-lock guidance | ✅ Done |
| Plugin manager: isolated loading, metadata validation, version registry, enable/disable | ✅ Done |
| Manufacturer plugins: Google, Samsung, Xiaomi, Motorola, OnePlus, OPPO/realme, vivo, Tecno/Infinix | ✅ Done (brand-level) |
| Chipset engines: Qualcomm, MediaTek, Unisoc, Samsung Exynos (identification + service-mode guidance) | ✅ Done |
| Plugin contract test framework ([docs/PLUGINS.md](docs/PLUGINS.md)) | ✅ Done |
| Workspace backups (SQLite snapshot + reports, SHA-256 manifest) with verified restore on next start | ✅ Done |
| Automatic diagnosis on the dashboard, firmware search, history CSV export, keyboard shortcuts | ✅ Done |
| Windows package (PyInstaller) and release workflow (builds and attaches zip + `.sha256`) | ✅ Done |
| In-app updates from GitHub Releases: check, release notes, SHA-256-verified download, side-by-side install, restart | ✅ Done |

<table>
  <tr>
    <td><img src="docs/screenshots/device-manager.png" alt="Device Manager"></td>
    <td><img src="docs/screenshots/firmware-manager.png" alt="Firmware Manager"></td>
  </tr>
  <tr>
    <td align="center"><sub>Device Manager: confirmed ADB/Fastboot devices above the raw USB bus</sub></td>
    <td align="center"><sub>Firmware Manager: verified library with a compatibility report</sub></td>
  </tr>
</table>

<p align="center"><img src="docs/screenshots/diagnostics.png" alt="Diagnostics" width="49%"> <img src="docs/screenshots/flash-recovery.png" alt="Flash and Recovery" width="49%"></p>

<sub>Screenshots use the built-in <code>--demo</code> mode. Simulated devices, models and tools are named "Demo …".</sub>

## Quick start (Windows)

**Requirements:** Windows 10 or 11, Python 3.11+, Git.

```powershell
git clone https://github.com/hamxa8769/DroidWerk.git
cd DroidWerk
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

Or double-click **`run.bat`**: it creates the virtual environment on first run and starts the app.

### Keyboard shortcuts

| Keys | Action |
|---|---|
| `Ctrl+R` | Refresh devices |
| `Ctrl+1` … `Ctrl+9` | Dashboard, Device Manager, Firmware, Flash & Recovery, Diagnostics, Manufacturer Tools, Repair History, Plugin Manager, Settings |

### Updates

**Settings → Updates** checks GitHub Releases (on start-up by default, or with *Check for
updates*). A release installs only if it has a `DroidWerk-<version>-win64.zip` and a matching
`.sha256` asset. The new version is extracted next to the current one in
`%LOCALAPPDATA%\DroidWerk\updates\`, and *Restart into new version* launches it.

The repository is public, so update checks need no account or token. Current releases are
pre-releases: tick *Include pre-releases* in **Settings → Updates** to see them. A token in
`DROIDWERK_GITHUB_TOKEN` is only needed for a private fork; DroidWerk never stores it.

### Packaged app

`tools\build_windows.py` produces a one-folder Windows build. The packaged app keeps its
database, logs, firmware library, reports and backups in `%LOCALAPPDATA%\DroidWerk`.

### Connect a phone over ADB

1. Get Google's **SDK Platform-Tools**, either way:
   - In DroidWerk open **Settings → Platform-tools folder** and click **Download official tools**.
     DroidWerk fetches them from Google (`dl.google.com`), verifies Google's published checksum
     and installs them into its own data folder. Nothing is added to `PATH`.
   - Or install the **[SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools)**
     yourself (or via Android Studio / `PATH`) and point **Browse → Detect** at the folder.
2. On the phone: **Settings → About phone →** tap **Build number** 7 times, then
   **Developer options → USB debugging**.
3. Connect the cable, unlock the phone and accept **Allow USB debugging?**
4. The device appears in **Device Manager** with its confirmed model and Android version, and in
   the **top-bar device picker** that every page follows. Connect several phones and choose the
   active one from that picker. Samsung and some brands may need the manufacturer's USB driver.

DroidWerk only runs `adb devices -l`, `adb shell getprop`, `fastboot devices` and
`fastboot getvar all`. It never installs, reboots, flashes or changes anything on the device.

| Command | What it does |
|---|---|
| `.venv\Scripts\python main.py` | Start with real USB, ADB and Fastboot discovery |
| `.venv\Scripts\python tools\build_windows.py` | Build `dist/DroidWerk/DroidWerk.exe` and a zip (needs `requirements-build.txt`) |
| `.venv\Scripts\python main.py --demo` | Start with simulated USB, ADB and Fastboot devices (no phone needed; window title shows `[DEMO DATA]`) |

### Developer setup

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest              # unit + offscreen UI tests
.venv\Scripts\ruff check .                  # lint
.venv\Scripts\ruff format --check .         # formatting
.venv\Scripts\mypy                          # static types
.venv\Scripts\python tools\export_brand_assets.py   # regenerate PNG/ICO from SVG
.venv\Scripts\python tools\capture_screenshots.py   # regenerate README screenshots
```

## Architecture

```mermaid
flowchart LR
  UI["Presentation<br/>PySide6 pages"] -->|calls| SVC["Application services<br/>DeviceManager · Settings"]
  SVC --> COMM["Communication<br/>UsbManager · ConnectionMonitor"]
  SVC --> AND["AndroidService<br/>AdbManager · FastbootManager"]
  AND --> PT{{"Google platform-tools<br/>adb · fastboot (read-only)"}}
  SVC --> DATA["Data<br/>SQLite repositories"]
  COMM --> BACK{{"USB backend"}}
  BACK --> WIN["WindowsPnpBackend<br/>(Get-CimInstance)"]
  BACK --> MOCK["MockUsbBackend<br/>(tests · demo)"]
  SVC --> PLUG["PluginManager<br/>8 brands · 4 chipset engines"]
```

- **Layered and injected.** `app/core/application.py` is the only place that picks concrete
  implementations. Tests swap in a mock USB backend and an in-memory database.
- **The UI never talks to devices.** Scans run on a worker thread through `BackgroundRunner`.
- **Failures are values.** `UsbManager.scan()` always returns a structured `UsbScanResult`, so
  the UI shows the real reason instead of crashing or presenting stale data as current.

Read more in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```text
DroidWerk/
├── main.py                  # entry point (--demo flag)
├── app/
│   ├── core/                # composition root, configuration, logging, device + Android services, demo data
│   ├── communication/       # USB discovery, platform-tools locator, ADB and Fastboot (read-only)
│   ├── database/            # SQLite connection, migrations, models, repositories
│   ├── firmware/            # checksum, package parser, compatibility, library manager
│   ├── diagnostics/         # connection, boot, modem rules, report generator, service
│   ├── recovery/            # operations, official guides, account guidance, validator
│   └── ui/                  # theme, widgets, pages, main window
├── plugins/                 # base classes + 8 manufacturer plugins + 4 chipset engines
├── tests/                   # pytest suite (mock devices, offscreen Qt)
├── assets/branding/         # logo, wordmark, PNG and ICO exports
├── docs/                    # architecture, roadmap, safety, branding
└── data/ · logs/            # runtime data (git-ignored)
```

## Safety and responsible use

DroidWerk is for devices **you own or are authorised to service**. By design it will **not**
implement FRP or account-verification bypass, screen-lock defeat, credential extraction,
anti-theft removal, or IMEI/modem identity changes. Unsupported requests are answered with the
official recovery route instead. See [docs/SAFETY.md](docs/SAFETY.md).

Engineering guarantees already enforced in v0.1:

- Serial numbers and IMEI-shaped numbers are **redacted before** reaching any log, console or report.
- Device history stores **no serial numbers**.
- USB identification is labelled as a **hint**. Facts shown as *confirmed* come from the device over ADB/Fastboot.
- Only allow-listed properties are kept: `ro.serialno` and every account-related property are discarded on parse.
- adb/fastboot run with argument lists (never a shell), and device serials are validated before use.
- Dry-run mode is **on by default**. Turning it off needs a confirmation, and only reboot operations can run live. Firmware flashing is plan-only.
- Every operation is recorded as *succeeded* only after the device confirms the result (step 10).

## Known limitations (v0.7)

- USB discovery is **Windows-only**. Other platforms show a clear "not implemented" message.
- Vendor ID ≠ phone brand: many MediaTek-based phones (for example Tecno and Infinix) report MediaTek's ID.
- With **two identical phones** attached, composite interfaces cannot be matched to a specific phone from Windows IDs alone, so they are left unattached.
- Model and Android version need USB debugging enabled and authorised. Without platform-tools the UI shows **"Needs ADB"**.
- Fastboot mode cannot report the Android version (the bootloader does not know it).
- Firmware metadata is read only for documented formats; other packages are stored and hashed with manually entered details. Compatibility is reported as *unknown* rather than guessed.
- Live firmware flashing and sideloading are intentionally disabled: DroidWerk shows the verified plan and points to the official tools.
- Bootloop detection needs the app to watch the device for a few minutes (≥3 reconnects in 5 minutes).
- Plugins claim brand-level support only. No individual model is listed as tested until it has been verified on hardware.
- Workspace backups cover DroidWerk's own data, not firmware files or phone data (use the official phone backup tools).
- Real-hardware testing so far covers the USB backend and the packaged app start-up. ADB/Fastboot code paths are tested against captured command output. ADB/Fastboot parsing is covered by tests that use captured output.
- The first scan uses PowerShell/CIM and typically takes 1–3 seconds.

## Roadmap

Phase 1 Foundation ✅ → Phase 2 ADB/Fastboot ✅ → Phase 3 Firmware ✅ → Phase 4 Diagnostics and recovery ✅
→ Phase 5 Plugins ✅ → Phase 6 Polish ✅ → Phase 7 Guided firmware workflow (in progress) → v1.0 after
real-hardware verification. Details: [docs/ROADMAP.md](docs/ROADMAP.md). Where the project goes next,
and how it compares with commercial tools: [docs/FEATURE-RESEARCH.md](docs/FEATURE-RESEARCH.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the plugin guide in [docs/PLUGINS.md](docs/PLUGINS.md). Security issues: [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). "Android" is a trademark of Google LLC. "DROID" is a trademark of Lucasfilm Ltd.
Manufacturer names are used only to identify hardware. DroidWerk is not affiliated with or
endorsed by any of them.

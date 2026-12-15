<p align="center">
  <img src="assets/branding/png/wordmark.png" alt="DroidWerk: Android Service Suite" width="560">
</p>

<p align="center">
  <b>A modular, owner-authorised Android servicing and diagnostics suite for Windows.</b><br>
  Python · PySide6 · SQLite · plugin architecture
</p>

<p align="center">
  <img alt="Status" src="https://img.shields.io/badge/status-pre--alpha%20·%20Phase%201-F59E0B">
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

> **Project status: v0.1, Phase 1 (Foundation).** The app launches, detects USB hardware,
> stores history in SQLite and writes redacted structured logs. ADB/Fastboot, firmware
> management, diagnostics and plugins are on the [roadmap](docs/ROADMAP.md) and are clearly
> labelled **Planned** inside the app.

![Dashboard](docs/screenshots/dashboard.png)

## Features

| Area | v0.1 status |
|---|---|
| Dark "workshop console" UI with live device hero, console and nine-section navigation | ✅ Done |
| USB discovery through Windows Plug and Play (read-only, no extra drivers) | ✅ Done |
| Android vendor detection (16 OEMs, 3 chipset makers) with mode and driver hints | ✅ Done (hints) |
| Missing-driver detection (Windows problem code 28) | ✅ Done |
| Connection monitor: arrivals and removals, glitch-tolerant | ✅ Done |
| SQLite database with versioned migrations (devices, firmware, operations, diagnostics, plugins, settings) | ✅ Done |
| Structured JSON-lines logging with automatic serial and IMEI redaction | ✅ Done |
| Repair history, settings persistence, dry-run safety mode (locked on) | ✅ Done |
| ADB / Fastboot identification | 🕒 Phase 2 |
| Firmware import, SHA-256 verification, compatibility checks | 🕒 Phase 3 |
| Boot diagnostics, official recovery guidance, reports | 🕒 Phase 4 |
| Manufacturer and chipset plugins | 🕒 Phase 5 (interface defined) |

<table>
  <tr>
    <td><img src="docs/screenshots/device-manager.png" alt="Device Manager"></td>
    <td><img src="docs/screenshots/settings.png" alt="Settings"></td>
  </tr>
  <tr>
    <td align="center"><sub>Device Manager: live USB bus with vendor, mode and driver hints</sub></td>
    <td align="center"><sub>Settings: safety mode, polling and storage</sub></td>
  </tr>
</table>

<sub>Screenshots use the built-in <code>--demo</code> backend. Simulated devices are named "Demo …".</sub>

## Quick start (Windows)

**Requirements:** Windows 10 or 11, Python 3.11+, Git.

```powershell
git clone https://github.com/<your-username>/DroidWerk.git
cd DroidWerk
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

Or double-click **`run.bat`**: it creates the virtual environment on first run and starts the app.

| Command | What it does |
|---|---|
| `.venv\Scripts\python main.py` | Start with real USB discovery |
| `.venv\Scripts\python main.py --demo` | Start with simulated devices (no phone needed; window title shows `[DEMO DATA]`) |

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
  SVC --> DATA["Data<br/>SQLite repositories"]
  COMM --> BACK{{"USB backend"}}
  BACK --> WIN["WindowsPnpBackend<br/>(Get-CimInstance)"]
  BACK --> MOCK["MockUsbBackend<br/>(tests · demo)"]
  SVC -.->|Phase 5| PLUG["Plugins<br/>Samsung · Xiaomi · MTK · Qualcomm …"]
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
│   ├── core/                # composition root, configuration, logging, device manager
│   ├── communication/       # USB discovery, vendor tables, connection monitor (ADB/Fastboot: Phase 2)
│   ├── database/            # SQLite connection, migrations, models, repositories
│   ├── firmware/            # Phase 3 (labelled placeholders)
│   ├── diagnostics/         # Phase 4 (labelled placeholders)
│   ├── recovery/            # Phase 4 (labelled placeholders)
│   └── ui/                  # theme, widgets, pages, main window
├── plugins/base/interface.py  # DevicePlugin contract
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
- Identification is labelled as a **hint** until it is confirmed over ADB/Fastboot.
- Dry-run mode is **on and locked**: there are no device-modifying operations yet.

## Known limitations (v0.1)

- USB discovery is **Windows-only**. Other platforms show a clear "not implemented" message.
- Vendor ID ≠ phone brand: many MediaTek-based phones (for example Tecno and Infinix) report MediaTek's ID.
- With **two identical phones** attached, composite interfaces cannot be matched to a specific phone from Windows IDs alone, so they are left unattached.
- Model, Android version and build number need ADB (Phase 2), so the UI shows **"Needs ADB"**.
- The first scan uses PowerShell/CIM and typically takes 1–3 seconds.

## Roadmap

Phase 1 Foundation ✅ → Phase 2 ADB/Fastboot → Phase 3 Firmware → Phase 4 Diagnostics and recovery
→ Phase 5 Plugins → Phase 6 Polish. Details: [docs/ROADMAP.md](docs/ROADMAP.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Security issues: [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). "Android" is a trademark of Google LLC. "DROID" is a trademark of Lucasfilm Ltd.
Manufacturer names are used only to identify hardware. DroidWerk is not affiliated with or
endorsed by any of them.

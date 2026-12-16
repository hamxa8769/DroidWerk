# Architecture

DroidWerk uses a layered architecture with manual dependency injection. Each layer depends only
on the layers below it, and every boundary is an interface that tests can replace.

```mermaid
flowchart TB
  subgraph Presentation["Presentation · app/ui"]
    MW[MainWindow] --> DASH[DashboardPage]
    MW --> DEV[DevicePanel]
    MW --> HIST[HistoryPanel]
    MW --> SET[SettingsPanel]
    MW --> RUN[BackgroundRunner]
  end
  subgraph Services["Application services · app/core"]
    CTX[AppContext / build_context]
    DM[DeviceManager]
    CFG[Settings]
    LOG[Structured logging + redaction]
  end
  subgraph Comm["Communication · app/communication"]
    UM[UsbManager] --> UB{{UsbBackend protocol}}
    CM[ConnectionMonitor] --> UM
    UB --> WPB[WindowsPnpBackend]
    UB --> MB[MockUsbBackend]
  end
  subgraph Android["Android identification"]
    AS[AndroidService] --> ADBM[AdbManager]
    AS --> FBM[FastbootManager]
    LOC[PlatformToolsLocator] -.finds.-> ADBM
    LOC -.finds.-> FBM
  end
  subgraph Data["Data · app/database"]
    DB[(SQLite)] --- REPO[Repositories]
  end
  RUN -->|worker thread| DM
  DM --> CM
  DM --> AS
  DM --> REPO
  CFG --> REPO
```

## Layers

| Layer | Package | Responsibility | Status |
|---|---|---|---|
| Presentation | `app/ui` | Pages, theme, widgets. Never touches devices or SQL directly. | v0.1 |
| Application services | `app/core` | Wiring, settings, logging, device coordination. Phase 4 adds the operation manager. | v0.1 |
| Communication | `app/communication` | USB discovery and monitoring, platform-tools locator, read-only ADB and Fastboot. | v0.2 |
| Firmware | `app/firmware` | Import, checksum, compatibility. | Phase 3 |
| Diagnostics / Recovery | `app/diagnostics`, `app/recovery` | Software-fault diagnosis and official recovery guidance. | Phase 4 |
| Plugins | `plugins/` | Brand and chipset specific logic behind `DevicePlugin`. | Phase 5 |
| Data | `app/database` | SQLite connection, migrations, repositories. | v0.1 |

## Key decisions

**Composition root.** `build_context()` in `app/core/application.py` is the only function that
chooses concrete classes. The app passes the platform default, while tests pass
`MockUsbBackend` and `":memory:"`.

**Windows USB discovery without drivers.** `WindowsPnpBackend` runs one read-only PowerShell
query (`Get-CimInstance Win32_PnPEntity`) and parses its JSON. This avoids shipping libusb or
WinUSB drivers in Phase 1. Composite devices are grouped by matching `&MI_xx` interface
entries to their parent's VID:PID.

**Hints, not claims.** USB vendor IDs often identify the chipset maker rather than the phone
brand, so the UI labels them *vendor hint* and *mode hint*. Model and Android version stay
"Needs ADB" until the device itself reports them.

**Read-only Android identification.** `AdbManager` runs only `devices -l` and
`shell getprop`, and `FastbootManager` runs only `devices` and `getvar all`. Commands are argument
lists (no shell), serials are validated against adb's character set, and parsed output passes an
allow-list (`IDENTITY_PROPS`, `IDENTITY_VARS`), so `ro.serialno` and account data are dropped
immediately. `AndroidService` reads properties once per *(source, serial, state)*, so an
authorisation change triggers a fresh read while normal polling only lists devices. A failed
listing keeps the last known devices, and a failed property read is retried on the next poll.

**Firmware library.** `FirmwareManager.import_package` copies and hashes in one streaming pass
into `data/firmware/<manufacturer>/<model>/` via a `.part` file that is only renamed after
verification and duplicate checks pass. `firmware_parser` recognises Google factory images, AOSP
OTA packages and Samsung Odin components; `compatibility.check_compatibility` produces an
evidence list and never upgrades *unknown* to *compatible*. Long tasks run through
`ProgressRunner` with a `CancelToken`.

**Confirmed vs. hint history.** When a USB device's serial matches an ADB/Fastboot identity,
only the confirmed record is stored. Transient states such as `unauthorized` are not recorded.

**Errors as values.** `UsbManager.scan()` never raises. It returns `UsbScanResult(success,
error, ...)`. `ConnectionMonitor` keeps the previous device set when a scan fails, so a
temporary glitch is never reported as a disconnect.

**Privacy by construction.** `SensitiveValueRegistry` collects serials and USB instance IDs as
they are discovered. `RedactionFilter` replaces them (and any 14 to 16 digit IMEI-shaped number)
with stable hashed tokens such as `<serial:3f9a1c0e>` on every log handler, including the
UI console. The `devices` table has no serial column.

**Versioned schema.** `PRAGMA user_version` tracks the schema version. Migrations run inside
transactions, and a database from a newer app version is refused instead of being damaged.

## Plugins

`PluginManager` loads `plugins/<name>/plugin.py` from its file path, validates `PluginMetadata`
and isolates import, validation and initialisation failures per plugin. `ManufacturerPlugin`
and `ChipsetPlugin` implement the shared `DevicePlugin` interface from configuration. Plugin
operations are executed only through `OperationManager`, so plugins cannot bypass the
safety workflow. See [PLUGINS.md](PLUGINS.md).

## Data model

```mermaid
erDiagram
  devices ||--o{ operations : "device_id"
  devices ||--o{ diagnostics : "device_id"
  devices {
    int id PK
    text manufacturer
    text model
    text chipset
    text android_version
    text build_number
    text connection_mode
    text detected_at
  }
  firmware {
    int id PK
    text manufacturer
    text model
    text version
    text region
    text package_path
    text checksum
    text source
    text verification_status
  }
  operations {
    int id PK
    int device_id FK
    text operation_type
    text status
    text started_at
    text completed_at
    text result
    text error_message
  }
  diagnostics {
    int id PK
    int device_id FK
    text diagnostic_type
    text report_path
    text created_at
  }
  plugins {
    int id PK
    text plugin_name UK
    text version
    int enabled
    text status
  }
  settings {
    text key PK
    text value
  }
```

## Operation safety sequence

`app/core/operation_manager.py` implements the workflow every device operation must pass:
identify device → verify connection → validate compatibility → validate firmware source and
integrity → check prerequisites → explain data loss → explicit user confirmation → execute →
capture logs → verify result. Steps 1-6 are a side-effect-free *preflight* that also feeds the
confirmation dialog. An operation is recorded as `succeeded` only after step 10 confirms the
result on the device. Dry runs stop after step 7 and are recorded as `dry-run:<key>`.
Operations declare `live_supported`; the firmware plans set it to `False`, which forces a dry run.

## Diagnostics

`DiagnosticsService` combines rule sets in `app/diagnostics` (connection, boot, modem). Each rule
returns `Finding(code, severity, category, detail, recommendation)` so the software vs. possible
hardware distinction is explicit. `BootMonitor` keeps a connection timeline for bootloop
detection. `ReportGenerator` writes redacted JSON and HTML reports and records them in the
`diagnostics` table.

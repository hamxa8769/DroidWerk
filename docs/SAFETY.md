# Safety and Responsible Use

DroidWerk exists to repair and learn on **devices you own or are authorised to service**.

## Never implemented

These capabilities are out of scope permanently. Pull requests adding them will be closed.

- Factory Reset Protection (FRP) or Google/manufacturer account-verification bypass
- Screen-lock defeat, credential or password extraction
- Anti-theft, carrier-lock or activation-lock removal
- **iOS:** iCloud Activation Lock bypass, passcode / Screen Time removal, "iCloud unlock", or
  any jailbreak/exploit — the iOS equivalents of the bans above
- Generating, rewriting, cloning or altering IMEI, MEID or other modem identity
- Undocumented exploits or authentication bypass of chipset boot modes
- Disabling manufacturer security checks or silently erasing user data

## What DroidWerk offers instead

| Situation | Legitimate route |
|---|---|
| Forgot Google account password | Google Account Recovery (accounts.google.com/signin/recovery) |
| Device asks for previous account after reset | Sign in with that account or provide proof of purchase to the manufacturer |
| Forgot screen lock | Manufacturer-documented factory reset (data is lost), then account sign-in |
| Lost or stolen device | Google Find My Device / manufacturer service, plus a carrier report |
| Corrupt software / bootloop | Official recovery mode, official firmware via the manufacturer's tool or service centre |

## Device commands used (v0.4)

| Tool | Commands | Effect on device |
|---|---|---|
| adb | `devices -l`, `shell getprop`, `shell dumpsys battery` | None (read-only) |
| adb | `reboot [recovery\|bootloader\|fastboot]` | Reboot only, via the 10-step workflow |
| fastboot | `devices`, `getvar all` | None (read-only) |
| fastboot | `reboot [bootloader\|recovery\|fastboot]` | Reboot only, via the 10-step workflow |
| idevice_id (iOS) | `-l` | None (read-only): list attached UDIDs |
| ideviceinfo (iOS) | `-u <udid>`, `-q com.apple.mobile.battery` | None (read-only): lockdown identity and battery |
| adb | `-s <serial> logcat -v threadtime` | None (read-only): stream the log buffer |
| ideviceinfo (iOS) | `-u <udid> -q com.apple.disk_usage` | None (read-only): storage total/free |
| idevicebackup2 (iOS) | `-u <udid> backup --full <dir>` | Reads data off the device to the PC; never writes to or modifies the device |
| scrcpy | `--serial <serial>` (external process) | Mirrors/controls the screen over the authorised ADB channel; installs/flashes nothing |

iOS identification uses only the read-only libimobiledevice subcommands above. DroidWerk never
restores, activates, or pairs-to-wipe an iOS device, and the UDID and serial are redacted in
logs like Android serials.

A test (`test_fastboot_module_has_no_write_commands`) fails if flash, erase, oem, boot-image,
update, set_active or format commands appear in the Fastboot manager. Factory-image flashing
and OTA sideloading exist only as **dry-run plans**.

## Firmware library rules (v0.3)

- An import requires a stated source and confirmation that it came from the manufacturer or an authorised source.
- A package whose SHA-256 (or embedded Odin MD5) does not match its reference is rejected and deleted.
- Packages are only read for metadata. Nothing inside a package is executed, and metadata reads are size-capped.
- Compatibility is *unknown* unless the device and the package both state a matching codename.
- Removal deletes files only inside `data/firmware/`.

## Update rules (v0.7)

- Updates come only from the configured GitHub repository over HTTPS.
- A release without a `.sha256` asset, or whose download does not match it, is never installed.
- Packages are extracted with path-traversal and size checks, into a new folder beside the running version. The current version is never overwritten.
- Tokens for private repositories are read from the environment per request and never stored or logged.

## Platform-tools installer rules (v0.8)

- Only Google's own URLs are contacted: the package manifest and the archive, both on `dl.google.com` over HTTPS. No device or user data is sent.
- Only the newest **stable** platform-tools build is chosen (preview/dev channels are ignored).
- The download must match both the size and the SHA-1 checksum published in Google's manifest, or it is deleted and nothing is installed.
- Tools are extracted (with path-traversal and size checks) into `data/platform-tools`. `PATH` and other system settings are left untouched.

## Pixel firmware download rules (v0.11)

- Builds are read only from Google's own factory-image and full-OTA pages, and downloaded only from `dl.google.com`, over HTTPS. No device or user data is sent.
- Google's Terms and Conditions are **never** accepted automatically: the user ticks "I accept" in the dialog, and only then is the acceptance cookie sent.
- Every download is checked against the SHA-256 Google publishes; a mismatch deletes the file and nothing is added to the library.
- This feature finds and downloads firmware only. Flashing is still not implemented (dry-run plans only).

## Flash safety (v0.12)

- Live flashing stays **disabled** (dry-run plans only) until it is verified on real hardware. The plan still runs every check and shows the exact official commands.
- Before a flash plan is confirmed, a **restore point** is saved: the device's exact current build (fingerprint, build id, bootloader, slot), with no serial. DroidWerk also checks whether the matching restore image for that build is already in the library.
- A full partition backup needs root or an unlocked bootloader, which DroidWerk does not do; the restore point plus a matching factory image is the safe stand-in.
- Confirming a flash requires typing the device model, on top of the data-loss warning, the ≥50 % battery check, the no-downgrade rule, and the ownership/backup attestations.

## Engineering rules

1. Identify the device, verify the connection and validate compatibility before any action.
2. Accept only firmware from trusted manufacturer or authorised sources, with a verified SHA-256.
3. Explain possible data loss and obtain explicit confirmation before any destructive step.
4. Never report success without verifying the result.
5. Never write personal identifiers to logs. Redaction is automatic and tested.
6. Provide dry-run simulation wherever an operation supports it.
7. Never downgrade automatically. Never flash unverified or mismatched packages.

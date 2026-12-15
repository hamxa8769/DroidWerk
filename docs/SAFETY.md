# Safety and Responsible Use

DroidWerk exists to repair and learn on **devices you own or are authorised to service**.

## Never implemented

These capabilities are out of scope permanently. Pull requests adding them will be closed.

- Factory Reset Protection (FRP) or Google/manufacturer account-verification bypass
- Screen-lock defeat, credential or password extraction
- Anti-theft, carrier-lock or activation-lock removal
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

## Engineering rules

1. Identify the device, verify the connection and validate compatibility before any action.
2. Accept only firmware from trusted manufacturer or authorised sources, with a verified SHA-256.
3. Explain possible data loss and obtain explicit confirmation before any destructive step.
4. Never report success without verifying the result.
5. Never write personal identifiers to logs. Redaction is automatic and tested.
6. Provide dry-run simulation wherever an operation supports it.
7. Never downgrade automatically. Never flash unverified or mismatched packages.

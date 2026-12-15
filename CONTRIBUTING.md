# Contributing to DroidWerk

Thanks for your interest! Please read [docs/SAFETY.md](docs/SAFETY.md) first: contributions that
bypass device security will not be accepted.

## Setup

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

## Before opening a pull request

```powershell
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\mypy
.venv\Scripts\python -m pytest
```

All four must pass (CI runs the same commands).

## Guidelines

- **Branches:** `feat/…`, `fix/…`, `docs/…`, `chore/…`.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/), e.g. `feat(usb): detect fastboot mode`.
- **Layers:** UI code calls services and never runs device commands or SQL directly.
- **Honesty:** never fake detection results or report success without verification. Label unfinished features `Planned: Phase N`.
- **Tests:** every new behaviour gets a test with a mock device. Never test destructive operations on a valuable phone.
- **Docs:** public functions get docstrings. Update the README, CHANGELOG and roadmap when behaviour changes.
- **Privacy:** never log serials, IMEIs, account names or file contents from a device.

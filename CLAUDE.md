# DroidWerk: notes for AI coding agents

- Python 3.11, PySide6, SQLite. Windows is the target platform. The venv is at `.venv`.
- Checks (all must pass): `.venv\Scripts\ruff check .`, `.venv\Scripts\ruff format --check .`,
  `.venv\Scripts\mypy`, `.venv\Scripts\python -m pytest`.
- Run: `.venv\Scripts\python main.py` (real USB) or `--demo` (labelled simulated devices).
- Layering: `app/ui` → `app/core` services → `app/communication` / `app/database`. The UI never
  runs device commands or SQL. Wire new services in `app/core/application.py::build_context`.
- Colours live only in `app/ui/theme.py::PALETTE` (mirrored in `docs/BRANDING.md`). Qt QSS has no
  `letter-spacing`: use `widgets.set_tracking` / `caps_label`.
- `PageHeader.action_row` is the right-side layout (do not name it `actions`, which shadows `QWidget.actions`).
- Never fake detection, never claim success without verification, label unfinished work
  "Planned: Phase N". No FRP/lock bypass, credential extraction or IMEI changes (docs/SAFETY.md).
- Never log serials or IMEIs. Register new identifiers with `SENSITIVE_VALUES.register()`.
- Work phase by phase (docs/ROADMAP.md) and wait for approval before starting the next phase.

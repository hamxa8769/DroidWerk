"""DroidWerk entry point.

Run from the project root::

    .venv\\Scripts\\python main.py            # normal start
    .venv\\Scripts\\python main.py --demo     # simulated devices, no hardware needed
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FROZEN = bool(getattr(sys, "frozen", False))
#: Bundled read-only files (assets, plugins). In the packaged app this is PyInstaller's folder.
BUNDLE = Path(getattr(sys, "_MEIPASS", ROOT))


def data_root() -> Path:
    """Writable folder for the database, logs, firmware and reports."""
    if FROZEN:
        import os

        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "DroidWerk"
    return ROOT


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(prog="droidwerk", description="DroidWerk desktop app")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="use simulated USB devices (clearly labelled 'Demo') instead of real hardware",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Start the Qt application and return its exit code."""
    args = parse_args(sys.argv[1:] if argv is None else argv)

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app import APP_NAME
    from app.core.application import build_context
    from app.database.database import DatabaseError
    from app.ui.main_window import MainWindow
    from app.ui.theme import stylesheet

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(stylesheet())
    icon_file = BUNDLE / "assets" / "branding" / "droidwerk.ico"
    icon = str(icon_file if icon_file.exists() else BUNDLE / "assets" / "branding" / "logo.svg")
    app.setWindowIcon(QIcon(icon))

    try:
        from app.core.demo import demo_context_kwargs

        extra = demo_context_kwargs() if args.demo else {}
        ctx = build_context(data_root(), assets_dir=BUNDLE / "assets", **extra)
    except DatabaseError as exc:
        QMessageBox.critical(None, APP_NAME, f"The database could not be opened:\n\n{exc}")
        return 1

    window = MainWindow(ctx, icon_path=icon)
    if args.demo:
        window.setWindowTitle(window.windowTitle() + "  [DEMO DATA]")
    window.show()
    code = app.exec()
    ctx.shutdown()
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())

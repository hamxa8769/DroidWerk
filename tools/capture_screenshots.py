"""Render README screenshots offscreen using the clearly-labelled demo backend.

Usage (from the project root)::

    .venv\\Scripts\\python tools\\capture_screenshots.py

Writes PNG files to ``docs/screenshots/``. No hardware is needed and nothing is written to the
real database (an in-memory database is used).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault(
        "QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
    )

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.application import build_context  # noqa: E402
from app.core.demo import demo_context_kwargs  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.theme import stylesheet  # noqa: E402

OUT = ROOT / "docs" / "screenshots"
PAGES = (
    ("dashboard", "dashboard"),
    ("devices", "device-manager"),
    ("firmware", "planned-module"),
    ("settings", "settings"),
)


def main_capture() -> int:
    """Capture each page after the first demo scan has completed."""
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(stylesheet())
    ctx = build_context(
        ROOT, database_path=":memory:", console_logging=False, **demo_context_kwargs()
    )
    window = MainWindow(ctx)
    window.resize(1440, 900)
    window.show()

    def capture() -> None:
        for key, filename in PAGES:
            window.show_page(key)
            if key == "devices":
                window.device_panel.table.selectRow(0)
            app.processEvents()
            path = OUT / f"{filename}.png"
            window.grab().save(str(path))
            print(f"wrote {path.relative_to(ROOT)}")
        app.quit()

    QTimer.singleShot(1800, capture)
    app.exec()
    ctx.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main_capture())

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


def _demo_backend():  # type: ignore[no-untyped-def]
    """Simulated devices for screenshots and UI work without a phone attached."""
    from app.communication.usb_manager import MockUsbBackend, UsbDevice, UsbInterface

    return MockUsbBackend(
        [
            UsbDevice(
                instance_id="USB\\VID_04E8&PID_6860\\DEMO0000SERIAL01",
                vendor_id="04E8",
                product_id="6860",
                name="Demo Samsung Composite Device",
                manufacturer="Demo (simulated)",
                status="OK",
                interfaces=(UsbInterface("Demo ADB Interface"), UsbInterface("Demo MTP")),
                serial="DEMO0000SERIAL01",
            ),
            UsbDevice(
                instance_id="USB\\VID_0E8D&PID_2000\\5&DEMO&0&2",
                vendor_id="0E8D",
                product_id="2000",
                name="Demo MediaTek PreLoader USB VCOM",
                manufacturer="Demo (simulated)",
                status="Error",
                problem_code=28,
            ),
            UsbDevice(
                instance_id="USB\\VID_046D&PID_C52B\\6&DEMO&0&1",
                vendor_id="046D",
                product_id="C52B",
                name="Demo USB Receiver",
                status="OK",
            ),
        ]
    )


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
    icon_file = ROOT / "assets" / "branding" / "droidwerk.ico"
    icon = str(icon_file if icon_file.exists() else ROOT / "assets" / "branding" / "logo.svg")
    app.setWindowIcon(QIcon(icon))

    try:
        ctx = build_context(ROOT, usb_backend=_demo_backend() if args.demo else None)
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

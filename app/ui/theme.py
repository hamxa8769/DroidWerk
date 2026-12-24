"""DroidWerk visual system: palette, typography, icons and the global Qt style sheet.

Design language: "workshop console". A near-black canvas with a faint engineering grid,
layered glass-like surfaces, **amber** for actions and brand, and **signal cyan** for live data.
The single source of truth for colours is :data:`PALETTE` (mirrored in docs/BRANDING.md).
"""

from __future__ import annotations

from types import MappingProxyType

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap

PALETTE = MappingProxyType(
    {
        "bg": "#07090D",
        "bg_elevated": "#0C1118",
        "surface": "#101722",
        "surface_alt": "#172131",
        "border": "#1E2A3A",
        "border_bright": "#2B3B52",
        "text": "#E6EDF5",
        "text_muted": "#8B98AB",
        "text_dim": "#5B6778",
        "accent": "#F59E0B",
        "accent_hover": "#FBBF24",
        "accent_deep": "#D97706",
        "signal": "#22D3EE",
        "success": "#22C55E",
        "warning": "#F97316",
        "danger": "#EF4444",
    }
)

UI_FONTS = '"Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif'
DISPLAY_FONTS = '"Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", sans-serif'
MONO_FONTS = '"Cascadia Mono", "Cascadia Code", Consolas, monospace'

# Windows 11 ships "Segoe Fluent Icons"; Windows 10 ships "Segoe MDL2 Assets" with the
# same code points for the glyphs below.
_ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")

GLYPHS = MappingProxyType(
    {
        "dashboard": "",  # Home
        "device": "",  # CellPhone
        "firmware": "",  # Download
        "flash": "",  # LightningBolt
        "diagnostics": "",  # Health
        "tools": "",  # Repair
        "live": "",  # TVMonitor (screen mirror / live)
        "history": "",  # History
        "plugins": "",  # Puzzle
        "settings": "",  # Settings
        "refresh": "",  # Refresh
        "usb": "",  # USB
        "shield": "",  # Shield
    }
)


def rgba(hex_color: str, alpha: float) -> str:
    """Return a QSS ``rgba()`` string for ``hex_color`` at ``alpha`` (0 to 1)."""
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {round(alpha * 255)})"


def icon_font_family() -> str | None:
    """Return the first installed icon font family, or ``None``."""
    families = set(QFontDatabase.families())
    return next((f for f in _ICON_FONTS if f in families), None)


def glyph_icon(name: str, color: str, size: int = 20) -> QIcon:
    """Render a named Fluent glyph as an icon. Returns an empty icon if no icon font exists."""
    family = icon_font_family()
    if family is None or name not in GLYPHS:
        return QIcon()
    scale = 2  # render at 2x for crisp HiDPI output
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    font = QFont(family)
    font.setPixelSize(int(size * scale * 0.8))
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(
        QRectF(0, 0, size * scale, size * scale), Qt.AlignmentFlag.AlignCenter, GLYPHS[name]
    )
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return QIcon(pixmap)


def nav_icon(name: str) -> QIcon:
    """Navigation icon with a muted normal state and an amber selected state."""
    icon = QIcon()
    for mode, color in (
        (QIcon.Mode.Normal, PALETTE["text_muted"]),
        (QIcon.Mode.Selected, PALETTE["accent"]),
        (QIcon.Mode.Active, PALETTE["text"]),
    ):
        source = glyph_icon(name, color, 18)
        for pm_size in source.availableSizes():
            icon.addPixmap(source.pixmap(pm_size), mode)
    return icon


def stylesheet() -> str:
    """Return the global QSS built from :data:`PALETTE`."""
    p = PALETTE
    amber_soft = rgba(p["accent"], 0.12)
    amber_line = rgba(p["accent"], 0.55)
    cyan_soft = rgba(p["signal"], 0.12)
    return f"""
    QWidget {{
        color: {p["text"]};
        font-family: {UI_FONTS};
        font-size: 10pt;
        background: transparent;
    }}
    QMainWindow, #Root {{ background: {p["bg"]}; }}
    QToolTip {{
        background: {p["surface_alt"]}; color: {p["text"]};
        border: 1px solid {p["border_bright"]}; border-radius: 6px; padding: 6px 8px;
    }}

    /* ---------- Sidebar ---------- */
    #Sidebar {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {p["bg_elevated"]}, stop:1 {p["bg"]});
        border-right: 1px solid {p["border"]};
    }}
    #BrandName {{ font-family: {DISPLAY_FONTS}; font-size: 15pt; font-weight: 700; }}
    #BrandTagline {{ color: {p["text_dim"]}; font-size: 7pt; font-weight: 600;
 }}
    #NavSection {{ color: {p["text_dim"]}; font-size: 7pt; font-weight: 700;
 padding: 0 22px; }}
    #NavList {{ border: none; outline: none; }}
    #NavList::item {{
        padding: 9px 12px; margin: 1px 10px; border-radius: 8px;
        color: {p["text_muted"]}; border-left: 2px solid transparent;
    }}
    #NavList::item:hover {{ background: {rgba(p["text"], 0.04)}; color: {p["text"]}; }}
    #NavList::item:selected {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {rgba(p["accent"], 0.20)}, stop:1 {rgba(p["accent"], 0.02)});
        color: {p["text"]}; border-left: 2px solid {p["accent"]}; font-weight: 600;
    }}
    #SidebarFooter {{ color: {p["text_dim"]}; font-size: 8pt; }}

    /* ---------- Top bar ---------- */
    #TopBar {{ background: {rgba(p["bg_elevated"], 0.85)};
               border-bottom: 1px solid {p["border"]}; }}
    #Breadcrumb {{ color: {p["text_muted"]}; font-size: 9pt; }}
    #BreadcrumbCurrent {{ color: {p["text"]}; font-weight: 600; font-size: 9pt; }}

    /* ---------- Page header ---------- */
    #PageEyebrow {{ color: {p["accent"]}; font-size: 8pt; font-weight: 700;
 }}
    #PageTitle {{ font-family: {DISPLAY_FONTS}; font-size: 22pt; font-weight: 600; }}
    #PageSubtitle {{ color: {p["text_muted"]}; font-size: 10pt; }}
    #SectionTitle {{ color: {p["text_muted"]}; font-size: 8pt; font-weight: 700;
 }}

    /* ---------- Cards (glass panels) ---------- */
    #Card, #HeroCard {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {rgba(p["surface_alt"], 0.80)}, stop:1 {rgba(p["surface"], 0.85)});
        border: 1px solid {p["border"]}; border-radius: 14px;
    }}
    #Card:hover {{ border-color: {p["border_bright"]}; }}
    #HeroCard {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {rgba(p["surface_alt"], 0.95)}, stop:0.6 {rgba(p["surface"], 0.92)},
                    stop:1 {rgba(p["accent"], 0.10)});
        border: 1px solid {amber_line};
    }}
    #CardTitle {{ color: {p["text_muted"]}; font-size: 7.5pt; font-weight: 700;
 }}
    #CardValue {{ font-family: {DISPLAY_FONTS}; font-size: 15pt; font-weight: 600; }}
    #CardNote {{ color: {p["text_dim"]}; font-size: 8pt; }}
    #HeroTitle {{ font-family: {DISPLAY_FONTS}; font-size: 20pt; font-weight: 600; }}
    #HeroMeta {{ color: {p["text_muted"]}; font-family: {MONO_FONTS}; font-size: 9pt; }}
    #MonoValue {{ font-family: {MONO_FONTS}; color: {p["signal"]}; font-size: 9pt; }}

    /* ---------- Badges / chips ---------- */
    QLabel[badge="true"] {{
        border-radius: 10px; padding: 3px 10px; font-size: 7.5pt; font-weight: 700;

    }}
    QLabel[tone="success"] {{ background: {rgba(p["success"], 0.14)}; color: {p["success"]};
                              border: 1px solid {rgba(p["success"], 0.35)}; }}
    QLabel[tone="warning"] {{ background: {rgba(p["warning"], 0.14)}; color: {p["warning"]};
                              border: 1px solid {rgba(p["warning"], 0.35)}; }}
    QLabel[tone="danger"]  {{ background: {rgba(p["danger"], 0.14)}; color: {p["danger"]};
                              border: 1px solid {rgba(p["danger"], 0.35)}; }}
    QLabel[tone="info"]    {{ background: {cyan_soft}; color: {p["signal"]};
                              border: 1px solid {rgba(p["signal"], 0.35)}; }}
    QLabel[tone="muted"]   {{ background: {rgba(p["text"], 0.05)}; color: {p["text_muted"]};
                              border: 1px solid {p["border"]}; }}
    QLabel[tone="accent"]  {{ background: {amber_soft}; color: {p["accent"]};
                              border: 1px solid {rgba(p["accent"], 0.40)}; }}

    /* ---------- Buttons ---------- */
    QPushButton {{
        background: {rgba(p["text"], 0.04)}; border: 1px solid {p["border_bright"]};
        border-radius: 8px; padding: 8px 16px; font-weight: 600;
    }}
    QPushButton:hover {{ border-color: {p["accent"]}; background: {amber_soft}; }}
    QPushButton:disabled {{ color: {p["text_dim"]}; border-color: {p["border"]}; }}
    QPushButton[primary="true"] {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {p["accent_hover"]}, stop:1 {p["accent_deep"]});
        color: #14100A; border: none;
    }}
    QPushButton[primary="true"]:hover {{ background: {p["accent_hover"]}; }}
    QPushButton[primary="true"]:pressed {{ background: {p["accent_deep"]}; }}
    QPushButton[primary="true"]:disabled {{ background: {p["surface_alt"]};
                                            color: {p["text_dim"]}; }}

    /* ---------- Inputs ---------- */
    QCheckBox {{ spacing: 10px; }}
    QCheckBox::indicator {{
        width: 18px; height: 18px; border-radius: 5px;
        border: 1px solid {p["border_bright"]}; background: {p["bg_elevated"]};
    }}
    QCheckBox::indicator:hover {{ border-color: {p["accent"]}; }}
    QCheckBox::indicator:checked {{ background: {p["accent"]}; border-color: {p["accent"]}; }}
    QCheckBox::indicator:checked:disabled {{ background: {p["accent_deep"]}; }}
    QSpinBox, QComboBox, QLineEdit {{
        background: {p["bg_elevated"]}; border: 1px solid {p["border_bright"]};
        border-radius: 8px; padding: 6px 10px; min-height: 20px;
        selection-background-color: {p["accent"]}; selection-color: #14100A;
    }}
    QSpinBox:focus, QComboBox:focus, QLineEdit:focus {{ border-color: {p["accent"]}; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background: {p["surface_alt"]}; border: 1px solid {p["border_bright"]};
        selection-background-color: {amber_soft}; selection-color: {p["text"]}; outline: none;
    }}

    /* ---------- Tables ---------- */
    QTableWidget {{
        background: {rgba(p["surface"], 0.70)};
        alternate-background-color: {rgba(p["text"], 0.015)};
        border: 1px solid {p["border"]}; border-radius: 12px; gridline-color: transparent;
        selection-background-color: {rgba(p["accent"], 0.16)}; selection-color: {p["text"]};
    }}
    QTableWidget::item {{ padding: 6px 8px; border-bottom: 1px solid {rgba(p["border"], 0.6)}; }}
    QTableWidget:disabled {{ color: {p["text_dim"]}; }}
    QHeaderView {{ background: transparent; }}
    QHeaderView::section {{
        background: transparent; color: {p["text_dim"]}; border: none;
        border-bottom: 1px solid {p["border_bright"]}; padding: 9px 8px;
        font-size: 7.5pt; font-weight: 700;
    }}
    QTableCornerButton::section {{ background: transparent; border: none; }}

    /* ---------- Console ---------- */
    #ConsoleHeader {{ background: {p["bg_elevated"]}; border-top: 1px solid {p["border"]}; }}
    #ConsoleTitle {{ color: {p["text_muted"]}; font-size: 7.5pt; font-weight: 700;
 }}
    #LogView {{
        background: #05070A; color: #C9D4E0; border: none;
        font-family: {MONO_FONTS}; font-size: 9pt;
        selection-background-color: {rgba(p["accent"], 0.30)};
    }}
    #ConsoleToggle {{ background: transparent; border: none; padding: 2px 8px;
                      color: {p["text_muted"]}; font-weight: 600; }}
    #ConsoleToggle:hover {{ color: {p["accent"]}; }}

    /* ---------- Chrome ---------- */
    QStatusBar {{ background: {p["bg_elevated"]}; color: {p["text_dim"]};
                  border-top: 1px solid {p["border"]}; font-size: 8pt; }}
    QStatusBar::item {{ border: none; }}
    QSplitter::handle {{ background: {p["border"]}; }}
    QSplitter::handle:hover {{ background: {p["accent"]}; }}
    QScrollArea {{ border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
    QScrollBar::handle:vertical {{ background: {p["border_bright"]}; border-radius: 3px;
                                   min-height: 32px; }}
    QScrollBar::handle:vertical:hover {{ background: {p["accent_deep"]}; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px 4px; }}
    QScrollBar::handle:horizontal {{ background: {p["border_bright"]}; border-radius: 3px; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page
        {{ background: none; height: 0; width: 0; }}
    QMessageBox {{ background: {p["surface"]}; }}
    """

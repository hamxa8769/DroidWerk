"""Reusable DroidWerk widgets: chips, headers, stat cards, live pulse and grid canvas."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import PALETTE, glyph_icon

TONES = ("success", "warning", "danger", "info", "muted", "accent")


def set_tracking(label: QLabel, spacing_px: float) -> QLabel:
    """Apply letter-spacing (QSS cannot) for small all-caps labels."""
    font = label.font()
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing_px)
    label.setFont(font)
    return label


def caps_label(text: str, object_name: str = "SectionTitle", spacing: float = 1.6) -> QLabel:
    """Small uppercase label with tracking, used for section and card titles."""
    label = QLabel(text.upper())
    label.setObjectName(object_name)
    return set_tracking(label, spacing)


def apply_glow(widget: QWidget, color: str, radius: int = 36, alpha: float = 0.35) -> None:
    """Give ``widget`` a soft coloured glow."""
    effect = QGraphicsDropShadowEffect(widget)
    glow = QColor(color)
    glow.setAlphaF(alpha)
    effect.setColor(glow)
    effect.setBlurRadius(radius)
    effect.setOffset(0, 0)
    widget.setGraphicsEffect(effect)


class Badge(QLabel):
    """Rounded status chip. ``tone`` is one of :data:`TONES`."""

    def __init__(self, text: str = "", tone: str = "muted", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setProperty("badge", True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        set_tracking(self, 0.8)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        """Change the colour and re-polish so the style sheet applies."""
        if tone not in TONES:
            raise ValueError(f"Unknown tone {tone!r}")
        self.setProperty("tone", tone)
        self.style().unpolish(self)
        self.style().polish(self)

    def update_badge(self, text: str, tone: str) -> None:
        """Set text and tone together."""
        self.setText(text)
        self.set_tone(tone)

    def tone(self) -> str:
        """Current tone (used by tests)."""
        return str(self.property("tone"))


class PageHeader(QWidget):
    """Eyebrow, title and subtitle at the top of a page, with a right-aligned action row."""

    def __init__(
        self, title: str, subtitle: str, eyebrow: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        if eyebrow:
            texts.addWidget(caps_label(eyebrow, "PageEyebrow", 3))
        title_label = QLabel(title)
        title_label.setObjectName("PageTitle")
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("PageSubtitle")
        subtitle_label.setWordWrap(True)
        texts.addWidget(title_label)
        texts.addWidget(subtitle_label)
        layout.addLayout(texts, 1)
        self.action_row = QHBoxLayout()
        self.action_row.setSpacing(10)
        layout.addLayout(self.action_row)
        layout.setAlignment(self.action_row, Qt.AlignmentFlag.AlignBottom)


class StatCard(QFrame):
    """Dashboard tile: glyph, caption, main value and a small note."""

    def __init__(
        self,
        title: str,
        value: str = "-",
        note: str = "",
        glyph: str = "",
        accent: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumHeight(118)
        self._accent = accent or PALETTE["accent"]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        if glyph:
            icon = glyph_icon(glyph, self._accent, 16)
            if not icon.isNull():
                icon_label = QLabel()
                icon_label.setPixmap(icon.pixmap(16, 16))
                top.addWidget(icon_label)
        top.addWidget(caps_label(title, "CardTitle", 1.6))
        top.addStretch(1)
        layout.addLayout(top)

        self._value = QLabel(value)
        self._value.setObjectName("CardValue")
        self._value.setWordWrap(True)
        self._note = QLabel(note)
        self._note.setObjectName("CardNote")
        self._note.setWordWrap(True)
        layout.addWidget(self._value)
        layout.addWidget(self._note)
        layout.addStretch(1)

    def set_value(self, value: str, note: str | None = None) -> None:
        """Update the main value and, optionally, the note."""
        self._value.setText(value)
        if note is not None:
            self._note.setText(note)

    def value_text(self) -> str:
        """Current main value (used by tests)."""
        return self._value.text()

    def note_text(self) -> str:
        """Current note (used by tests)."""
        return self._note.text()


class PulseIndicator(QWidget):
    """Animated radar-style status orb.

    States: ``idle`` (dim, no animation), ``scanning`` (cyan sweep), ``connected``
    (amber pulse rings), ``error`` (red, steady).
    """

    STATES = ("idle", "scanning", "connected", "error")

    def __init__(self, size: int = 132, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._state = "idle"
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    @property
    def state(self) -> str:
        """Current state name."""
        return self._state

    def set_state(self, state: str) -> None:
        """Switch state and start or stop the animation."""
        if state not in self.STATES:
            raise ValueError(f"Unknown state {state!r}")
        self._state = state
        if state in ("scanning", "connected"):
            self._timer.start()
        else:
            self._timer.stop()
            self._phase = 0.0
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.012) % 1.0
        self.update()

    def _color(self) -> QColor:
        return QColor(
            {
                "idle": PALETTE["text_dim"],
                "scanning": PALETTE["signal"],
                "connected": PALETTE["accent"],
                "error": PALETTE["danger"],
            }[self._state]
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw glow, rings, the animated sweep or pulses, and the core."""
        del event
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        c = QPointF(w / 2, w / 2)
        r = w / 2 - 2
        color = self._color()

        glow = QRadialGradient(c, r)
        g0 = QColor(color)
        g0.setAlphaF(0.22)
        g1 = QColor(color)
        g1.setAlphaF(0.0)
        glow.setColorAt(0.0, g0)
        glow.setColorAt(1.0, g1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, r, r)

        ring = QColor(color)
        for frac, alpha in ((0.92, 0.18), (0.66, 0.28), (0.40, 0.40)):
            ring.setAlphaF(alpha)
            p.setPen(QPen(ring, 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, r * frac, r * frac)

        if self._state == "connected":
            for offset in (0.0, 0.5):
                t = (self._phase * 1.4 + offset) % 1.0
                pulse = QColor(color)
                pulse.setAlphaF(max(0.0, 0.7 * (1 - t)))
                p.setPen(QPen(pulse, 2.0))
                p.drawEllipse(c, r * (0.30 + 0.62 * t), r * (0.30 + 0.62 * t))
        elif self._state == "scanning":
            sweep = QColor(color)
            sweep.setAlphaF(0.45)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(sweep)
            path = QPainterPath(c)
            rect = QRectF(c.x() - r * 0.92, c.y() - r * 0.92, r * 1.84, r * 1.84)
            path.arcTo(rect, -self._phase * 360 * 2, 38)
            path.closeSubpath()
            p.drawPath(path)

        core = QColor(color)
        p.setPen(Qt.PenStyle.NoPen)
        core.setAlphaF(0.95)
        p.setBrush(core)
        p.drawEllipse(c, r * 0.16, r * 0.16)
        hi = QColor("#FFFFFF")
        hi.setAlphaF(0.55)
        p.setBrush(hi)
        p.drawEllipse(QPointF(c.x() - r * 0.05, c.y() - r * 0.05), r * 0.05, r * 0.05)
        p.end()


class GridCanvas(QWidget):
    """Content background: faint engineering grid with a warm glow in the top-right."""

    def __init__(self, parent: QWidget | None = None, cell: int = 32) -> None:
        super().__init__(parent)
        self._cell = cell
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the canvas, grid lines and accent glows."""
        del event
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(PALETTE["bg"]))

        line = QColor(PALETTE["border"])
        line.setAlphaF(0.35)
        p.setPen(QPen(line, 1))
        for x in range(0, w, self._cell):
            p.drawLine(x, 0, x, h)
        for y in range(0, h, self._cell):
            p.drawLine(0, y, w, y)

        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for center, radius, hex_color, alpha in (
            (QPointF(w * 0.92, -h * 0.05), max(w, h) * 0.55, PALETTE["accent"], 0.10),
            (QPointF(-w * 0.05, h * 1.05), max(w, h) * 0.45, PALETTE["signal"], 0.05),
        ):
            grad = QRadialGradient(center, radius)
            c0 = QColor(hex_color)
            c0.setAlphaF(alpha)
            c1 = QColor(hex_color)
            c1.setAlphaF(0.0)
            grad.setColorAt(0, c0)
            grad.setColorAt(1, c1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawEllipse(center, radius, radius)
        p.end()


class PlannedPage(QWidget):
    """Honest placeholder for a module that is not built yet."""

    def __init__(
        self, title: str, phase: int, summary: str, items: list[str], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)
        header = PageHeader(title, summary, eyebrow=f"Module · Phase {phase}")
        header.action_row.addWidget(Badge(f"PLANNED · PHASE {phase}", "info"))
        layout.addWidget(header)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(10)
        card_layout.addWidget(caps_label("Not available in v0.1", "CardTitle"))
        intro = QLabel("This module will provide:")
        intro.setObjectName("PageSubtitle")
        card_layout.addWidget(intro)
        for item in items:
            row = QHBoxLayout()
            dot = QLabel("▸")
            dot.setStyleSheet(f"color: {PALETTE['accent']};")
            text = QLabel(item)
            text.setWordWrap(True)
            row.addWidget(dot)
            row.addWidget(text, 1)
            card_layout.addLayout(row)
        note = QLabel("Nothing on this page performs any device operation yet.")
        note.setObjectName("CardNote")
        card_layout.addSpacing(6)
        card_layout.addWidget(note)
        layout.addWidget(card)
        layout.addStretch(1)

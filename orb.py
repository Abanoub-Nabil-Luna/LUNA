"""LUNA orb: one living indicator with four calm states.

idle       slow breathing
thinking   deeper, slower breathing
listening  expanding ripples
executing  faster pulse

A single 30 fps timer advances a phase value; it runs only while the widget
is visible, the window is not minimised and reduced motion is off.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from .theme.motion import system_reduces_motion
from .theme.tokens import ORB_PROFILES, VIOLET_TOKENS

_FRAME_MS = 33
_SMOOTHING_MS = 280.0


class LunaOrb(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(190, 190)
        self.setMaximumSize(232, 232)
        self.setAccessibleName("LUNA")
        self._state = "idle"
        self._phase = 0.0
        self._breath = ORB_PROFILES["idle"]["breath"]
        self._ring = ORB_PROFILES["idle"]["ring"]
        self._ripple = ORB_PROFILES["idle"]["ripple"]
        self._period_ms = float(ORB_PROFILES["idle"]["period_ms"])
        self._last = None
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_MS)
        self._timer.timeout.connect(self._on_timer)

    # -- public API ---------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    @property
    def phase(self) -> float:
        return self._phase

    def set_state(self, state: str) -> None:
        if state not in ORB_PROFILES:
            state = "idle"
        self._state = state
        if self.isVisible() and not self._reduced():
            self._ensure_running()
        self.update()

    def tick(self, dt_ms: float) -> None:
        """Advance the animation by dt_ms. Public so tests can drive it."""
        target = ORB_PROFILES[self._state]
        mix = 1.0 - math.exp(-dt_ms / _SMOOTHING_MS)
        self._breath += (target["breath"] - self._breath) * mix
        self._ring += (target["ring"] - self._ring) * mix
        self._ripple += (target["ripple"] - self._ripple) * mix
        # The period eases too, and the phase advances by the live period, so a
        # state change never makes the pulse jump.
        self._period_ms += (target["period_ms"] - self._period_ms) * mix
        self._phase = (self._phase + dt_ms / self._period_ms) % 1.0
        self.update()

    # -- lifecycle ----------------------------------------------------
    @staticmethod
    def _reduced() -> bool:
        return system_reduces_motion()

    def _ensure_running(self) -> None:
        if not self._timer.isActive():
            self._last = None
            self._timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._reduced():
            self._ensure_running()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()
        self._last = None

    def _on_timer(self) -> None:
        top = self.window()
        if not self.isVisible() or (top is not None and top.isMinimized()):
            self._last = None
            return
        now = time.monotonic()
        dt = _FRAME_MS if self._last is None else min(100.0, (now - self._last) * 1000.0)
        self._last = now
        self.tick(dt)

    # -- painting -----------------------------------------------------
    def paintEvent(self, event):
        colors = VIOLET_TOKENS["color"]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2.0, self.height() / 2.0)
        unit = min(self.width(), self.height()) / 232.0
        wave = math.sin(2.0 * math.pi * self._phase)
        scale = 1.0 + self._breath * wave
        core = 50.0 * unit * scale

        accent = QColor(colors["accent"])

        halo = QRadialGradient(center, core * 2.4)
        halo_color = QColor(accent)
        halo_color.setAlpha(int(70 + 30 * self._ring * wave))
        halo.setColorAt(0.0, halo_color)
        halo.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(center, core * 2.4, core * 2.4)

        for index, (radius_factor, base_alpha, width) in enumerate(
            ((1.55, 40, 2), (2.05, 26, 3), (2.45, 16, 2))
        ):
            ring_color = QColor(accent)
            shimmer = 1.0 + self._ring * math.sin(2.0 * math.pi * self._phase - index * 0.9)
            ring_color.setAlpha(max(0, min(255, int(base_alpha * shimmer))))
            painter.setPen(QPen(ring_color, width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            radius = core * radius_factor
            painter.drawEllipse(center, radius, radius)

        if self._ripple > 0.02:
            for index in range(2):
                progress = (self._phase * 2.0 + index * 0.5) % 1.0
                radius = core * (1.1 + 1.5 * progress)
                ripple_color = QColor(colors["focus_ring"])
                ripple_color.setAlpha(int(120 * (1.0 - progress) ** 2 * min(1.0, self._ripple)))
                painter.setPen(QPen(ripple_color, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(center, radius, radius)

        body = QRadialGradient(QPointF(center.x() - core * 0.25, center.y() - core * 0.3), core * 1.5)
        body.setColorAt(0.0, QColor("#F4EFFF"))
        body.setColorAt(0.4, QColor(colors["focus_ring"]))
        body.setColorAt(0.78, QColor(colors["accent"]))
        body.setColorAt(1.0, QColor(colors["accent_bottom"]))
        painter.setPen(QPen(QColor(255, 255, 255, 90), 1))
        painter.setBrush(body)
        painter.drawEllipse(center, core, core)

        painter.setPen(QPen(QColor("#1A1240")))
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSizeF(max(8.0, 10.0 * unit))
        painter.setFont(font)
        painter.drawText(QRectF(center.x() - core, center.y() - 14, core * 2, 28),
                         Qt.AlignmentFlag.AlignCenter, "LUNA")
        painter.end()

"""LUNA Violet Glass backdrop: painted once, cached, blitted on every repaint.

No live blur. The glass look comes from layered translucent surfaces over this
static backdrop, which keeps repaints cheap on integrated graphics.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize
from PySide6.QtGui import (
    QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)

from .theme.tokens import VIOLET_TOKENS


class VioletBackdrop:
    def __init__(self) -> None:
        self._pixmap = None
        self._key = None

    def _render(self, width: int, height: int, dpr: float) -> QPixmap:
        colors = VIOLET_TOKENS["color"]
        pixmap = QPixmap(int(width * dpr), int(height * dpr))
        pixmap.setDevicePixelRatio(dpr)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        base = QLinearGradient(0, 0, width, height)
        base.setColorAt(0.0, QColor(colors["bg_top_left"]))
        base.setColorAt(0.55, QColor(colors["bg_mid"]))
        base.setColorAt(1.0, QColor(colors["bg_deep"]))
        painter.fillRect(QRectF(0, 0, width, height), base)

        reach = max(width, height)
        violet = QColor(colors["glow_violet"])
        violet.setAlpha(78)
        top_right = QRadialGradient(QPointF(width * 0.86, height * 0.06), reach * 0.5)
        top_right.setColorAt(0.0, violet)
        top_right.setColorAt(1.0, QColor(violet.red(), violet.green(), violet.blue(), 0))
        painter.fillRect(QRectF(0, 0, width, height), top_right)

        indigo = QColor(colors["glow_indigo"])
        indigo.setAlpha(60)
        bottom_left = QRadialGradient(QPointF(width * 0.1, height * 0.98), reach * 0.45)
        bottom_left.setColorAt(0.0, indigo)
        bottom_left.setColorAt(1.0, QColor(indigo.red(), indigo.green(), indigo.blue(), 0))
        painter.fillRect(QRectF(0, 0, width, height), bottom_left)

        # Two faint light arcs; they sit behind every panel.
        pen = QPen(QColor(183, 166, 255, 22), 2)
        painter.setPen(pen)
        for offset in (0.2, 0.62):
            start_y = height * offset
            path = QPainterPath()
            path.moveTo(-80, start_y)
            path.cubicTo(width * 0.22, start_y - 170, width * 0.72, start_y + 200,
                         width + 100, start_y - 24)
            painter.drawPath(path)
        painter.end()
        return pixmap

    def paint(self, painter: QPainter, size: QSize) -> None:
        width, height = max(1, size.width()), max(1, size.height())
        dpr = painter.device().devicePixelRatioF()
        key = (width, height, dpr)
        if self._pixmap is None or self._key != key:
            self._pixmap = self._render(width, height, dpr)
            self._key = key
        painter.drawPixmap(0, 0, self._pixmap)


_BACKDROP = VioletBackdrop()


def paint_backdrop(painter: QPainter, size: QSize) -> None:
    _BACKDROP.paint(painter, size)

"""LUNA Violet Glass: motion helpers for PySide6.

Rules this module enforces:
- Entering things use a strong ease-out curve; nothing uses ease-in.
- Fades are interruptible: a new fade starts from the current opacity.
- Reduced motion (Windows "Show animations" off, or LUNA_REDUCE_MOTION=1)
  keeps short opacity fades and removes stagger delays.
- Opacity effects are removed when the fade ends, so no widget keeps paying
  for an offscreen render pass.
- Keyboard-initiated actions are not animated: callers simply do not use
  these helpers for them.
"""

from __future__ import annotations

import os
import sys
from typing import Iterable, Optional

from PySide6.QtCore import (
    QAbstractAnimation, QEasingCurve, QEvent, QObject, QPointF,
    QPropertyAnimation, QTimer,
)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QTabWidget, QWidget

from .tokens import motion_duration, stagger_delays


def system_reduces_motion() -> bool:
    """True when the user asked the OS (or LUNA_REDUCE_MOTION) for less motion."""
    if os.environ.get("LUNA_REDUCE_MOTION", "").strip().lower() in ("1", "true", "yes"):
        return True
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            enabled = wintypes.BOOL(1)
            spi_getclientareaanimation = 0x1042
            ok = ctypes.windll.user32.SystemParametersInfoW(
                spi_getclientareaanimation, 0, ctypes.byref(enabled), 0
            )
            if ok:
                return not bool(enabled.value)
        except (AttributeError, OSError):
            return False
    return False


def ease_out() -> QEasingCurve:
    """cubic-bezier(0.23, 1, 0.32, 1): fast start, long soft landing."""
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0.23, 1.0), QPointF(0.32, 1.0), QPointF(1.0, 1.0))
    return curve


def ease_in_out() -> QEasingCurve:
    """cubic-bezier(0.77, 0, 0.175, 1): for movement that stays on screen."""
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0.77, 0.0), QPointF(0.175, 1.0), QPointF(1.0, 1.0))
    return curve


def _stop_previous(widget: QWidget) -> None:
    state = getattr(widget, "_luna_fade", None)
    if not state:
        return
    timer = state.get("timer")
    anim = state.get("anim")
    try:
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        if anim is not None:
            anim.stop()
            anim.deleteLater()
    except RuntimeError:
        pass
    widget._luna_fade = None


def fade_in(widget: QWidget, duration: str = "base", delay_ms: int = 0,
            from_opacity: Optional[float] = None) -> None:
    """Fade a widget in with an interruptible opacity animation."""
    if widget is None:
        return
    reduced = system_reduces_motion()
    ms = motion_duration(duration, reduced)
    if ms <= 0:
        return
    _stop_previous(widget)

    effect = widget.graphicsEffect()
    if not isinstance(effect, QGraphicsOpacityEffect):
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0 if from_opacity is None else from_opacity)
        widget.setGraphicsEffect(effect)
    elif from_opacity is not None:
        effect.setOpacity(from_opacity)

    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(effect.opacity())
    anim.setEndValue(1.0)
    anim.setEasingCurve(ease_out())

    def finish() -> None:
        try:
            if widget.graphicsEffect() is not None:
                widget.setGraphicsEffect(None)
        except RuntimeError:
            pass

    anim.finished.connect(finish)
    state = {"anim": anim, "timer": None}
    widget._luna_fade = state

    def begin() -> None:
        # Restart from the live opacity so an interrupted fade never jumps.
        anim.setStartValue(effect.opacity())
        anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)

    delay = 0 if reduced else max(0, int(delay_ms))
    if delay == 0:
        begin()
        return
    timer = QTimer(widget)
    timer.setSingleShot(True)
    timer.timeout.connect(begin)
    state["timer"] = timer
    timer.start(delay)


def stagger_reveal(widgets: Iterable[QWidget], duration: str = "base") -> None:
    """Group entrance: widgets start hidden, then fade in with uneven delays."""
    items = [widget for widget in widgets if widget is not None]
    delays = stagger_delays(len(items), system_reduces_motion())
    for widget, delay in zip(items, delays):
        fade_in(widget, duration, delay_ms=delay, from_opacity=0.0)


class _TabCrossfade(QObject):
    def __init__(self, tabs: QTabWidget):
        super().__init__(tabs)
        self._tabs = tabs
        tabs.currentChanged.connect(self._changed)

    def _changed(self, index: int) -> None:
        page = self._tabs.widget(index)
        if page is not None:
            fade_in(page, "page_in", from_opacity=0.0)


def install_tab_crossfade(tabs: QTabWidget) -> QObject:
    """Fade the incoming page when the user switches pages with the mouse."""
    return _TabCrossfade(tabs)


class _DialogFade(QObject):
    def __init__(self, dialog: QWidget):
        super().__init__(dialog)
        self._dialog = dialog
        self._anim: Optional[QPropertyAnimation] = None
        dialog.installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt naming)
        if watched is self._dialog and event.type() == QEvent.Type.Show and not event.spontaneous():
            self._play()
        return False

    def _play(self) -> None:
        if system_reduces_motion():
            self._dialog.setWindowOpacity(1.0)
            return
        self._dialog.setWindowOpacity(0.0)
        anim = QPropertyAnimation(self._dialog, b"windowOpacity", self._dialog)
        anim.setDuration(motion_duration("dialog_in"))
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(ease_out())
        self._anim = anim
        anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)


def install_dialog_fade(dialog: QWidget) -> QObject:
    """Fade a dialog in on show. Not for dialogs opened from a hotkey."""
    return _DialogFade(dialog)

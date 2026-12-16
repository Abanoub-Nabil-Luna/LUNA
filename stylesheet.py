"""LUNA Violet Glass: Qt stylesheet builder."""

from __future__ import annotations

from typing import Mapping

from .tokens import VIOLET_TOKENS


def build_stylesheet(theme: Mapping[str, str]) -> str:
    """Build the shared desktop stylesheet from the active LUNA theme."""
    c = VIOLET_TOKENS["color"]
    values = {
        "bg": theme["bg"],
        "card": theme["card"],
        "text": theme["text"],
        "accent": theme["accent"],
        "border": theme["border"],
        "field": theme["input"],
        "rail": _alpha(theme["card"], 222),
        "panel": _alpha(theme["card"], 218),
        "floating": _alpha(theme["card"], 242),
        "hover": _alpha(c["accent_soft"], 230),
        "scroll": _alpha(theme["accent"], 120),
        "accent_soft": c["accent_soft"],
        "accent_top": c["accent_top"],
        "accent_bottom": c["accent_bottom"],
        "border_strong": c["border_strong"],
        "border_active": c["border_active"],
        "focus": c["focus_ring"],
        "text_primary": c["text_primary"],
        "text_secondary": c["text_secondary"],
        "danger": c["status_danger"],
    }
    return _TEMPLATE % values


_TEMPLATE = """
    QWidget {
        background: transparent;
        color: %(text)s;
        font-family: "Segoe UI", "Tahoma", "Arial";
        font-size: 13px;
        selection-background-color: %(accent_soft)s;
        selection-color: %(text_primary)s;
    }
    QWidget#lunaWindow { background: transparent; border: 0; }
    QToolTip {
        background: %(card)s; color: %(text_primary)s;
        border: 1px solid %(border_strong)s; padding: 6px 8px;
    }

    /* Navigation rail */
    QFrame#navRail {
        background: %(rail)s; border: 1px solid %(border)s;
        border-radius: 28px;
    }
    QLabel#brand {
        color: %(accent)s; font-size: 17px; font-weight: 800; padding: 12px 4px;
    }
    QPushButton#navButton {
        background: transparent; border: 1px solid transparent;
        border-radius: 18px; min-width: 58px; min-height: 54px;
        padding: 7px 8px; font-weight: 600; color: %(text_secondary)s;
    }
    QPushButton#navButton:hover {
        background: %(field)s; border: 1px solid %(border)s; color: %(text_primary)s;
    }
    QPushButton#navButton:focus { border: 1px solid %(border_active)s; }
    QPushButton#navButton:checked {
        background: %(accent_soft)s; border: 1px solid %(accent)s;
        color: %(text_primary)s;
    }

    /* Header */
    QFrame#header {
        background: %(panel)s; border: 1px solid %(border)s;
        border-radius: 24px;
    }
    QLabel#island {
        background: %(field)s; border: 1px solid %(border)s;
        border-radius: 20px; padding: 9px 22px;
        color: %(text_primary)s; font-weight: 800;
    }
    QLabel#status { color: %(accent)s; font-weight: 750; padding: 0 8px; }
    QPushButton#windowControl, QPushButton#windowClose {
        background: transparent; border: 1px solid transparent;
        border-radius: 19px; min-width: 36px; max-width: 36px;
        min-height: 36px; max-height: 36px; padding: 0;
        font-size: 17px; font-weight: 700;
    }
    QPushButton#windowControl:hover {
        background: %(field)s; border-color: %(border)s;
    }
    QPushButton#windowClose:hover {
        background: %(danger)s; color: #1A0A10; border-color: %(danger)s;
    }
    QPushButton#windowControl:focus, QPushButton#windowClose:focus {
        border-color: %(focus)s;
    }

    /* Panels and content */
    QTabWidget::pane { border: 0; background: transparent; }
    QTextBrowser, QListWidget {
        background: %(panel)s; border: 1px solid %(border)s;
        border-radius: 26px; padding: 18px;
    }
    QListWidget::item { padding: 8px; border-radius: 12px; }
    QListWidget::item:selected {
        background: %(accent_soft)s; color: %(text_primary)s;
    }
    QFrame#composer {
        background: %(floating)s; border: 1px solid %(border)s;
        border-radius: 26px;
    }
    QFrame#statusDock {
        background: %(panel)s; border: 1px solid %(border)s;
        border-radius: 20px;
    }
    QFrame#glassCard {
        background: %(floating)s; border: 1px solid %(border)s;
        border-radius: 28px; min-height: 172px;
    }
    QFrame#workspacePanel {
        background: %(panel)s; border: 1px solid %(border)s;
        border-radius: 36px;
    }
    QFrame#workspaceSide {
        background: %(floating)s; border: 1px solid %(border)s;
        border-radius: 30px;
    }

    /* Inputs */
    QTextEdit {
        background: %(field)s; border: 1px solid %(border_strong)s;
        border-radius: 18px; padding: 12px 16px;
        color: %(text)s; selection-background-color: %(accent_soft)s;
    }
    QLineEdit, QComboBox, QSpinBox {
        background: %(field)s; border: 1px solid %(border_strong)s;
        border-radius: 13px; padding: 8px 11px; min-height: 22px;
    }
    QTextEdit:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
        border: 1px solid %(focus)s;
    }
    QComboBox::drop-down { border: 0; width: 26px; }
    QComboBox::down-arrow {
        width: 0; height: 0;
        border-left: 5px solid transparent; border-right: 5px solid transparent;
        border-top: 6px solid %(text_secondary)s;
    }
    QComboBox QAbstractItemView {
        background: %(card)s; border: 1px solid %(border_strong)s;
        selection-background-color: %(accent_soft)s;
        selection-color: %(text_primary)s; padding: 6px; outline: 0;
    }
    QCheckBox { spacing: 9px; padding: 4px; }
    QCheckBox::indicator {
        width: 18px; height: 18px; border-radius: 6px;
        background: %(field)s; border: 1px solid %(border_strong)s;
    }
    QCheckBox::indicator:checked {
        background: %(accent)s; border: 1px solid %(focus)s;
    }
    QCheckBox:focus { color: %(text_primary)s; }
    QScrollBar:vertical {
        background: transparent; width: 9px; margin: 5px 2px;
    }
    QScrollBar::handle:vertical {
        background: %(scroll)s; border-radius: 4px; min-height: 34px;
    }
    QScrollBar:horizontal {
        background: transparent; height: 9px; margin: 2px 5px;
    }
    QScrollBar::handle:horizontal {
        background: %(scroll)s; border-radius: 4px; min-width: 34px;
    }
    QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }

    /* Buttons. Press = 1 px shift + darker fill, instant (under 100 ms). */
    QPushButton {
        background: %(field)s; border: 1px solid %(border_strong)s;
        border-radius: 14px; padding: 9px 14px;
        min-height: 20px; color: %(text)s;
    }
    QPushButton:hover { border-color: %(accent)s; background: %(hover)s; }
    QPushButton:focus { border: 1px solid %(focus)s; }
    QPushButton:pressed {
        padding-top: 10px; padding-bottom: 8px; background: %(card)s;
    }
    QPushButton:checked {
        background: %(accent_soft)s; color: %(text_primary)s;
        border-color: %(accent)s;
    }
    QPushButton:disabled {
        color: %(text_secondary)s; border-color: %(border)s;
        background: %(panel)s;
    }
    QPushButton#primary {
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 %(accent_top)s, stop:1 %(accent_bottom)s);
        color: #FFFFFF; border: 1px solid %(accent)s;
        font-weight: 800; min-width: 92px; border-radius: 16px;
    }
    QPushButton#primary:pressed, QPushButton#heroCta:pressed {
        background: %(accent_bottom)s;
    }
    QPushButton#primary:focus, QPushButton#heroCta:focus {
        border: 1px solid %(focus)s;
    }

    /* Home */
    QLabel#heroTitle {
        color: %(text_primary)s; font-size: 40px; font-weight: 800;
    }
    QLabel#heroSubtitle { color: %(text_secondary)s; font-size: 16px; }
    QLabel#homeDate { color: %(text_secondary)s; font-size: 12px; }
    QPushButton#heroCta {
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 %(accent_top)s, stop:1 %(accent_bottom)s);
        color: #FFFFFF; border: 1px solid %(border_active)s;
        border-radius: 28px; font-size: 15px; font-weight: 800;
    }
    QPushButton#secondaryPill {
        background: %(floating)s; color: %(text_primary)s;
        border: 1px solid %(border_strong)s; border-radius: 20px;
        padding: 8px 16px;
    }
    QLabel#cardTitle { color: %(text_primary)s; font-size: 20px; font-weight: 750; }
    QLabel#cardDescription { color: %(text_secondary)s; font-size: 14px; }
    QLabel#statusValue { color: %(accent)s; font-size: 17px; font-weight: 800; }
    QLabel#pageTitle { color: %(text_primary)s; font-size: 36px; font-weight: 800; }
    QMessageBox, QDialog { background: %(bg)s; }
"""


def _alpha(hex_color: str, alpha: int) -> str:
    value = hex_color.lstrip("#")
    if len(value) != 6:
        return hex_color
    red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
    return "rgba(%d, %d, %d, %d)" % (red, green, blue, alpha)

"""LUNA Frost visual system — Qt stylesheet helpers."""

from __future__ import annotations

from typing import Mapping

from .tokens import FROST_TOKENS


def build_stylesheet(theme: Mapping[str, str]) -> str:
    """Build the shared desktop stylesheet from the active LUNA theme."""
    colors = FROST_TOKENS["color"]
    bg = theme["bg"]
    card = theme["card"]
    text = theme["text"]
    accent = theme["accent"]
    border = theme["border"]
    field = theme["input"]

    return """
    QWidget {
        background: transparent;
        color: %(text)s;
        font-family: "Segoe UI", "Tahoma", "Arial";
        font-size: 13px;
        selection-background-color: %(accent_soft)s;
        selection-color: %(text_primary)s;
    }
    QWidget#lunaWindow { background: transparent; border: 0; }
    QFrame#navRail {
        background: %(rail)s;
        border: 1px solid %(border)s;
        border-radius: 28px;
    }
    QLabel#brand {
        color: %(accent)s; font-size: 17px; font-weight: 800;
        padding: 12px 4px;
    }
    QPushButton#navButton {
        background: transparent; border: 1px solid transparent;
        border-radius: 18px; min-width: 58px; min-height: 54px;
        padding: 7px 8px; font-weight: 600;
    }
    QPushButton#navButton:hover {
        background: %(field)s; border: 1px solid %(border)s;
    }
    QPushButton#navButton:checked {
        background: %(accent_soft)s; border: 1px solid %(accent)s;
        color: %(text_primary)s;
    }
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
        background: #D9254A; color: white; border-color: #D9254A;
    }
    QTabWidget::pane { border: 0; background: transparent; }
    QTextBrowser, QListWidget {
        background: %(panel)s; border: 1px solid %(border)s;
        border-radius: 26px; padding: 18px;
    }
    QFrame#composer {
        background: %(floating)s; border: 1px solid %(border)s;
        border-radius: 26px;
    }
    QTextEdit {
        background: %(field)s; border: 1px solid %(border)s;
        border-radius: 18px; padding: 12px 16px;
        color: %(text)s; selection-background-color: %(accent_soft)s;
    }
    QFrame#statusDock {
        background: %(panel)s; border: 1px solid %(border)s;
        border-radius: 20px;
    }
    QPushButton {
        background: %(field)s; border: 1px solid %(border)s;
        border-radius: 14px; padding: 9px 14px;
        min-height: 20px; color: %(text)s;
    }
    QPushButton:hover {
        border-color: %(accent)s; background: %(hover)s;
    }
    QPushButton:pressed { padding-top: 10px; padding-bottom: 8px; }
    QPushButton:checked {
        background: %(accent_soft)s; color: %(text_primary)s;
        border-color: %(accent)s;
    }
    QPushButton#primary {
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 %(accent_top)s, stop:1 %(accent_bottom)s);
        color: white; border: 1px solid %(accent)s;
        font-weight: 800; min-width: 92px; border-radius: 16px;
    }
    QLineEdit, QComboBox, QSpinBox {
        background: %(field)s; border: 1px solid %(border)s;
        border-radius: 13px; padding: 8px 11px; min-height: 22px;
    }
    QComboBox QAbstractItemView {
        background: %(card)s; border: 1px solid %(border)s;
        selection-background-color: %(accent_soft)s;
        selection-color: %(text_primary)s; padding: 6px;
    }
    QCheckBox { spacing: 9px; padding: 4px; }
    QCheckBox::indicator {
        width: 18px; height: 18px; border-radius: 6px;
        background: %(field)s; border: 1px solid %(border)s;
    }
    QCheckBox::indicator:checked {
        background: %(accent)s; border: 1px solid %(accent)s;
    }
    QScrollBar:vertical {
        background: transparent; width: 9px; margin: 5px 2px;
    }
    QScrollBar::handle:vertical {
        background: %(scroll)s; border-radius: 4px; min-height: 34px;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QLabel#heroTitle {
        color: %(text_primary)s; font-size: 40px; font-weight: 800;
    }
    QLabel#heroSubtitle { color: %(text_secondary)s; font-size: 16px; }
    QLabel#homeDate { color: %(text_secondary)s; font-size: 12px; }
    QPushButton#heroCta {
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 %(accent_top)s, stop:1 %(accent_bottom)s);
        color: white; border: 1px solid %(border_active)s;
        border-radius: 28px; font-size: 15px; font-weight: 800;
    }
    QPushButton#secondaryPill {
        background: %(floating)s; color: %(text_primary)s;
        border: 1px solid %(border)s; border-radius: 20px;
        padding: 8px 16px;
    }
    QFrame#glassCard {
        background: %(floating)s; border: 1px solid %(border)s;
        border-radius: 28px; min-height: 172px;
    }
    QLabel#cardTitle { color: %(text_primary)s; font-size: 20px; font-weight: 750; }
    QLabel#cardDescription { color: %(text_secondary)s; font-size: 14px; }
    QLabel#statusValue { color: %(accent)s; font-size: 17px; font-weight: 800; }
    QFrame#workspacePanel {
        background: %(panel)s; border: 1px solid %(border)s;
        border-radius: 42px;
    }
    QFrame#workspaceSide {
        background: %(floating)s; border: 1px solid %(border)s;
        border-radius: 34px;
    }
    QLabel#pageTitle { color: %(text_primary)s; font-size: 36px; font-weight: 800; }
    QMessageBox, QDialog { background: %(bg)s; }
    """ % {
        "bg": bg,
        "card": card,
        "text": text,
        "accent": accent,
        "border": border,
        "field": field,
        "rail": _alpha(card, 222),
        "panel": _alpha(card, 218),
        "floating": _alpha(card, 242),
        "hover": _alpha(colors["accent_soft"], 210),
        "accent_soft": colors["accent_soft"],
        "accent_top": colors["accent_top"],
        "accent_bottom": colors["accent_bottom"],
        "border_active": colors["border_active"],
        "text_primary": colors["text_primary"],
        "text_secondary": colors["text_secondary"],
        "scroll": _alpha(accent, 105),
    }


def _alpha(hex_color: str, alpha: int) -> str:
    value = hex_color.lstrip("#")
    if len(value) != 6:
        return hex_color
    red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
    return "rgba(%d, %d, %d, %d)" % (red, green, blue, alpha)

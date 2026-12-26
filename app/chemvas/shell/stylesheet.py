from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from chemvas.shell.palette import PALETTE

if TYPE_CHECKING:
    from collections.abc import Mapping


def main_window_chrome_stylesheet(palette: Mapping[str, str]) -> str:
    return f"""
            QMainWindow {{
                background: {palette["surface_app"]};
            }}
            QMenuBar {{
                background: {palette["surface_bar"]};
                color: {palette["text"]};
                padding: 2px 4px;
            }}
            QMenuBar::item {{
                background: transparent;
                border-radius: 4px;
                padding: 4px 9px;
            }}
            QMenuBar::item:selected {{
                background: {palette["hover"]};
            }}
            QMenuBar::item:pressed {{
                background: {palette["pressed"]};
            }}
            QToolBar {{
                background: {palette["surface_bar"]};
                border: none;
                border-bottom: 1px solid {palette["border"]};
                spacing: 4px;
                padding: 2px 4px;
            }}
            QToolBar#topRoleToolbar {{
                padding: 2px 4px;
            }}
            QToolBar::separator {{
                background: {palette["border_soft"]};
                width: 1px;
                margin: 7px 5px;
            }}
            QToolBar#contextOptionsBar {{
                background: {palette["surface_context"]};
                border-bottom: 1px solid {palette["border"]};
                padding: 0px 4px;
            }}
            QToolBar QLabel#toolbarFieldLabel {{
                background: transparent;
                border: none;
                color: {palette["text_muted"]};
                margin: 0 3px;
            }}
            QToolBar QLabel#toolbarSectionLabel {{
                background: transparent;
                border: none;
                color: {palette["text_muted"]};
                font-size: 11px;
                font-weight: 600;
                letter-spacing: 0.4px;
                margin: 0 2px;
                padding: 2px 4px;
                text-transform: uppercase;
            }}
            QToolButton {{
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 2px;
                color: {palette["text"]};
            }}
            QToolButton:hover {{
                background: {palette["hover"]};
                border-color: transparent;
            }}
            QToolButton:pressed {{
                background: {palette["pressed"]};
                border-color: transparent;
            }}
            QToolButton:checked {{
                background: {palette["checked_bg"]};
                border-color: {palette["checked_border"]};
                color: {palette["checked_text"]};
            }}
            QToolButton:disabled {{
                color: {palette["text_faint"]};
                background: transparent;
                border-color: transparent;
            }}
            QLabel, QCheckBox, QGroupBox, QTabBar, QToolButton {{
                color: {palette["text"]};
            }}
            QTabWidget::pane {{
                border: 1px solid {palette["border"]};
                background: {palette["surface_panel"]};
            }}
            QTabBar::tab {{
                background: {palette["surface_app"]};
                padding: 6px 10px;
                border: 1px solid {palette["border"]};
                border-bottom: none;
                margin-right: 2px;
                color: {palette["text"]};
            }}
            QTabBar::tab:selected {{
                background: {palette["surface_canvas"]};
            }}
"""


def main_window_canvas_tab_stylesheet(palette: Mapping[str, str]) -> str:
    return f"""
            QTabWidget#canvasTabs {{
                background: {palette["surface_app"]};
            }}
            QTabWidget#canvasTabs::tab-bar {{
                alignment: left;
                left: 8px;
            }}
            QTabWidget#canvasTabs::pane {{
                border: 1px solid {palette["border"]};
                background: {palette["surface_canvas"]};
            }}
            QTabWidget#canvasTabs QTabBar {{
                background: {palette["surface_app"]};
                padding: 2px 6px 0 6px;
            }}
            QTabWidget#canvasTabs QTabBar::tab {{
                background: transparent;
                color: {palette["text_muted"]};
                border: 1px solid transparent;
                border-top: 2px solid transparent;
                border-bottom-left-radius: 6px;
                border-bottom-right-radius: 6px;
                padding: 3px 12px;
                margin: 0 2px 0 0;
            }}
            QTabWidget#canvasTabs QTabBar::tab:hover:!selected {{
                background: {palette["hover"]};
            }}
            QTabWidget#canvasTabs QTabBar::tab:selected {{
                background: {palette["surface_canvas"]};
                color: {palette["text"]};
                border-color: {palette["border"]};
                border-top-color: {palette["accent"]};
            }}
            QTabWidget#canvasTabs QTabBar QToolButton {{
                background: transparent;
                border: none;
                border-radius: 8px;
                color: {palette["text_muted"]};
                padding: 4px 6px;
            }}
            QTabWidget#canvasTabs QTabBar QToolButton:hover {{
                background: {palette["hover"]};
            }}
"""


def main_window_scrollbar_stylesheet(palette: Mapping[str, str]) -> str:
    return f"""
            QScrollBar:horizontal {{
                background: {palette["surface_desk"]};
                height: 10px;
                margin: 0;
                border: none;
            }}
            QScrollBar::handle:horizontal {{
                background: {palette["scrollbar"]};
                border: 2px solid {palette["surface_desk"]};
                border-radius: 5px;
                min-width: 36px;
            }}
            QScrollBar::handle:horizontal:hover {{
                background: {palette["scrollbar_hover"]};
            }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                background: transparent;
                border: none;
                width: 0px;
                subcontrol-origin: margin;
            }}
            QScrollBar::sub-line:horizontal {{
                subcontrol-position: left;
            }}
            QScrollBar::add-line:horizontal {{
                subcontrol-position: right;
            }}
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
                background: {palette["surface_desk"]};
            }}
            QScrollBar:vertical {{
                background: {palette["surface_desk"]};
                width: 10px;
                margin: 0;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {palette["scrollbar"]};
                border: 2px solid {palette["surface_desk"]};
                border-radius: 5px;
                min-height: 36px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {palette["scrollbar_hover"]};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: transparent;
                border: none;
                height: 0px;
                subcontrol-origin: margin;
            }}
            QScrollBar::sub-line:vertical {{
                subcontrol-position: top;
            }}
            QScrollBar::add-line:vertical {{
                subcontrol-position: bottom;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: {palette["surface_desk"]};
            }}
            QAbstractScrollArea::corner {{
                background: {palette["surface_desk"]};
                border: none;
            }}
"""


def main_window_form_stylesheet(palette: Mapping[str, str]) -> str:
    icons = (Path(__file__).resolve().parents[1] / "assets" / "icon").as_posix()
    return f"""
            QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{
                background: {palette["surface_input"]};
                border: 1px solid {palette["border_strong"]};
                border-radius: 8px;
                padding: 4px 7px;
                color: {palette["text"]};
                selection-background-color: {palette["checked_bg"]};
                selection-color: {palette["checked_text"]};
            }}
            QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
                border-color: {palette["accent"]};
            }}
            QSpinBox, QDoubleSpinBox {{
                background: {palette["surface_input"]};
                border: 1px solid {palette["border_strong"]};
                border-radius: 8px;
                padding: 2px 6px;
                color: {palette["text"]};
                selection-background-color: {palette["checked_bg"]};
                selection-color: {palette["checked_text"]};
            }}
            QComboBox {{
                padding-right: 32px;
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 30px;
                border: none;
                background: transparent;
            }}
            QComboBox::down-arrow {{
                image: url("{icons}/chevron-down.svg");
                width: 16px;
                height: 16px;
            }}
            QComboBox::down-arrow:disabled {{
                image: url("{icons}/chevron-down-disabled.svg");
            }}
            QSpinBox, QDoubleSpinBox {{
                padding-right: 29px;
            }}
            QSpinBox#rotateAngleInput, QDoubleSpinBox#bondLengthInput {{
                padding-right: 6px;
            }}
            QSpinBox::up-button, QDoubleSpinBox::up-button,
            QSpinBox::down-button, QDoubleSpinBox::down-button {{
                subcontrol-origin: border;
                width: 26px;
                border: none;
                background: transparent;
                margin-right: 3px;
            }}
            QSpinBox::up-button, QDoubleSpinBox::up-button {{
                subcontrol-position: top right;
                border-top-right-radius: 7px;
                margin-top: 1px;
            }}
            QSpinBox::down-button, QDoubleSpinBox::down-button {{
                subcontrol-position: bottom right;
                border-bottom-right-radius: 7px;
                margin-bottom: 1px;
            }}
            QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
            QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
                background: {palette["hover"]};
            }}
            QSpinBox::up-button:pressed, QDoubleSpinBox::up-button:pressed,
            QSpinBox::down-button:pressed, QDoubleSpinBox::down-button:pressed {{
                background: {palette["pressed"]};
            }}
            QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
                image: url("{icons}/chevron-up.svg");
                width: 12px;
                height: 12px;
                position: relative;
                top: 1px;
            }}
            QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
                image: url("{icons}/chevron-down.svg");
                width: 12px;
                height: 12px;
                position: relative;
                top: 1px;
            }}
            QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off,
            QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:off {{
                image: url("{icons}/chevron-up-disabled.svg");
            }}
            QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off,
            QDoubleSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:off {{
                image: url("{icons}/chevron-down-disabled.svg");
            }}
            QToolButton::menu-indicator, QPushButton::menu-indicator {{
                image: url("{icons}/chevron-down.svg");
                width: 12px;
                height: 12px;
                subcontrol-origin: padding;
                subcontrol-position: center right;
                right: 3px;
            }}
            QToolButton::menu-indicator:disabled, QPushButton::menu-indicator:disabled {{
                image: url("{icons}/chevron-down-disabled.svg");
            }}
            QComboBox QAbstractItemView {{
                background: {palette["surface_input"]};
                color: {palette["text"]};
                border: 1px solid {palette["border_strong"]};
                selection-background-color: {palette["checked_bg"]};
                selection-color: {palette["checked_text"]};
            }}
            QAbstractItemView {{
                background: {palette["surface_input"]};
                color: {palette["text"]};
                border: 1px solid {palette["border_strong"]};
            }}
            QAbstractItemView {{
                selection-background-color: {palette["selection_bg"]};
                selection-color: {palette["selection_text"]};
            }}
            QAbstractItemView::item {{
                background: transparent;
                color: {palette["text"]};
            }}
            QAbstractItemView::item:hover:!selected {{
                background: {palette["hover"]};
            }}
            QAbstractItemView::item:selected {{
                background: {palette["selection_bg"]};
                color: {palette["selection_text"]};
            }}
            QAbstractItemView::item:selected:!active {{
                background: {palette["selection_inactive_bg"]};
                color: {palette["selection_inactive_text"]};
            }}
            QTreeView {{
                show-decoration-selected: 1;
            }}
            QDialog QTreeWidget, QDialog QListWidget {{
                border-radius: 8px;
                padding: 4px;
            }}
            QDialog QListWidget::item {{
                padding: 6px 8px;
                border-radius: 5px;
            }}
            QHeaderView {{
                background: transparent;
                border: none;
            }}
            QHeaderView::section {{
                background: {palette["surface_input"]};
                color: {palette["text_muted"]};
                border: none;
                border-bottom: 1px solid {palette["border"]};
                padding: 5px 6px;
            }}
            QTreeView::branch:selected {{
                background: {palette["selection_bg"]};
            }}
            QTreeView::branch:selected:!active {{
                background: {palette["selection_inactive_bg"]};
            }}
            QComboBox QAbstractItemView::item:hover:!selected {{
                background: {palette["hover"]};
            }}
            QComboBox QAbstractItemView::item:selected,
            QComboBox QAbstractItemView::item:selected:!active {{
                background: {palette["checked_bg"]};
                color: {palette["checked_text"]};
            }}
            QPushButton {{
                color: {palette["text"]};
                border: 1px solid {palette["border_strong"]};
                border-radius: 8px;
                padding: 5px 12px;
                background: {palette["surface_input"]};
            }}
            QPushButton:hover {{
                background: {palette["hover"]};
                border-color: {palette["checked_border"]};
            }}
            QPushButton:pressed {{
                background: {palette["pressed"]};
            }}
            QMenu {{
                background: {palette["surface_input"]};
                border: 1px solid {palette["border"]};
                border-radius: 8px;
                padding: 5px 0;
            }}
            QMenu::item {{
                padding: 6px 24px 6px 12px;
                color: {palette["text"]};
            }}
            QMenu::item:disabled {{
                color: {palette["disabled_text"]};
            }}
            QMenu::item:selected:enabled {{
                background: {palette["hover"]};
                border-radius: 4px;
            }}
            QMenu::indicator {{
                width: 14px;
                height: 14px;
                left: 8px;
            }}
            QMenu::indicator:checked {{
                image: url("{icons}/check.svg");
            }}
            QMenu::right-arrow {{
                image: url("{icons}/chevron-right.svg");
                width: 12px;
                height: 12px;
                right: 8px;
            }}
            QMenu::right-arrow:disabled {{
                image: url("{icons}/chevron-right-disabled.svg");
            }}
            QMenu::separator {{
                height: 1px;
                background: {palette["border"]};
                margin: 4px 8px;
            }}
            QDialog, QMessageBox {{
                background: {palette["surface_bar"]};
            }}
            QDialog QLabel, QMessageBox QLabel {{
                color: {palette["text"]};
            }}
            QDialog QLabel[secondary="true"] {{
                color: {palette["text_muted"]};
            }}
            QDialog QLabel[sectionTitle="true"] {{
                font-weight: 600;
            }}
            QDialog QLabel[keyCap="true"] {{
                background: {palette["surface_input"]};
                border: 1px solid {palette["border_strong"]};
                border-radius: 5px;
                padding: 1px 6px;
            }}
            QScrollArea#shortcutsScroll, QWidget#shortcutsContent {{
                background: transparent;
            }}
            QMessageBox {{
                messagebox-information-icon: url("{icons}/alert-information.svg");
                messagebox-question-icon: url("{icons}/alert-question.svg");
                messagebox-warning-icon: url("{icons}/alert-warning.svg");
                messagebox-critical-icon: url("{icons}/alert-critical.svg");
            }}
            QCheckBox {{
                spacing: 7px;
            }}
            QCheckBox::indicator {{
                width: 14px;
                height: 14px;
                background: {palette["surface_input"]};
                border: 1px solid {palette["text_faint"]};
                border-radius: 4px;
            }}
            QCheckBox::indicator:hover, QCheckBox::indicator:focus {{
                border-color: {palette["accent"]};
            }}
            QCheckBox::indicator:checked {{
                background: {palette["accent_hover"]};
                border-color: {palette["accent_hover"]};
                image: url("{icons}/check-light.svg");
            }}
            QCheckBox::indicator:disabled {{
                background: {palette["surface_app"]};
                border-color: {palette["border_strong"]};
            }}
            QCheckBox::indicator:checked:disabled {{
                background: {palette["disabled_text"]};
                border-color: {palette["disabled_text"]};
            }}
            QDialog QLineEdit, QMessageBox QLineEdit {{
                background: {palette["surface_input"]};
                border: 1px solid {palette["border_strong"]};
                border-radius: 8px;
                padding: 3px 6px;
                color: {palette["text"]};
            }}
            QDialog QPushButton, QMessageBox QPushButton {{
                background: {palette["surface_input"]};
                border: 1px solid {palette["border_strong"]};
                border-radius: 8px;
                padding: 5px 14px;
                color: {palette["text"]};
            }}
            QDialog QPushButton:hover, QMessageBox QPushButton:hover {{
                background: {palette["hover"]};
                border-color: {palette["checked_border"]};
            }}
            QDialog QPushButton:pressed, QMessageBox QPushButton:pressed {{
                background: {palette["pressed"]};
            }}
            QDialog QPushButton:default, QMessageBox QPushButton:default {{
                background: {palette["accent_hover"]};
                border-color: {palette["accent_hover"]};
                color: {palette["accent_contrast"]};
            }}
            QDialog QPushButton:default:hover, QMessageBox QPushButton:default:hover,
            QDialog QPushButton:default:pressed, QMessageBox QPushButton:default:pressed {{
                background: {palette["accent_pressed"]};
                border-color: {palette["accent_pressed"]};
            }}
            QLabel:disabled, QCheckBox:disabled, QGroupBox:disabled,
            QDialog QLabel:disabled, QMessageBox QLabel:disabled {{
                color: {palette["disabled_text"]};
            }}
            QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled,
            QSpinBox:disabled, QDoubleSpinBox:disabled,
            QDialog QLineEdit:disabled, QMessageBox QLineEdit:disabled {{
                background: {palette["disabled_bg"]};
                border-color: {palette["disabled_border"]};
                color: {palette["disabled_text"]};
            }}
            QPushButton:disabled, QDialog QPushButton:disabled,
            QMessageBox QPushButton:disabled {{
                background: {palette["disabled_bg"]};
                border-color: {palette["disabled_border"]};
                color: {palette["disabled_text"]};
            }}
            QSlider::groove:horizontal {{
                height: 4px;
                background: {palette["border_strong"]};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                width: 16px;
                height: 16px;
                background: {palette["accent"]};
                border-radius: 8px;
                margin: -5px 0;
            }}
            QSlider::handle:horizontal:hover {{
                background: {palette["checked_text"]};
            }}
"""


def main_window_status_stylesheet(palette: Mapping[str, str]) -> str:
    return f"""
            QStatusBar {{
                background: {palette["surface_bar"]};
                border-top: 1px solid {palette["border"]};
                color: {palette["text_muted"]};
                padding: 2px 8px;
            }}
            QStatusBar[statusState="error"] {{
                background: {palette["danger_bg"]};
                border-top: 1px solid {palette["danger_border"]};
                color: {palette["danger_text"]};
            }}
            QStatusBar QLabel {{
                color: {palette["text_muted"]};
            }}
            QStatusBar QLabel#statusContextLabel {{
                border-left: 1px solid {palette["border"]};
                padding: 0 8px;
            }}
            QStatusBar QToolButton#statusZoomButton {{
                color: {palette["text_muted"]};
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
                font-size: 13px;
                min-width: 18px;
                padding: 1px 5px;
                margin: 0;
            }}
            QStatusBar QToolButton#statusZoomButton:hover {{
                background: {palette["hover"]};
                color: {palette["text"]};
            }}
            QStatusBar QToolButton#statusZoomButton:pressed {{
                background: {palette["pressed"]};
            }}
            QStatusBar QToolButton#statusZoomLabel {{
                color: {palette["text"]};
                font-size: 12px;
                font-weight: 500;
                border: 1px solid transparent;
                border-radius: 4px;
            }}
            QStatusBar QToolButton#statusRecoveryButton {{
                font-size: 12px;
            }}
            QStatusBar QToolButton#statusZoomLabel:hover {{
                background: {palette["hover"]};
            }}
            QStatusBar QToolButton#statusZoomLabel:pressed {{
                background: {palette["pressed"]};
            }}
            QStatusBar QFrame#statusZoomGroup {{
                background: {palette["surface_input"]};
                border: 1px solid {palette["border_strong"]};
                border-radius: 6px;
            }}
            QStatusBar QToolButton#statusZoomFitButton {{
                color: {palette["text_muted"]};
                background: transparent;
                border: 1px solid transparent;
                border-left: 1px solid {palette["border"]};
                border-radius: 0;
                font-size: 12px;
                font-weight: 500;
                min-width: 18px;
                padding: 1px 7px;
                margin: 0 0 0 2px;
            }}
            QStatusBar QToolButton#statusZoomFitButton:hover {{
                background: {palette["hover"]};
                color: {palette["text"]};
            }}
            QStatusBar QToolButton#statusZoomFitButton:pressed {{
                background: {palette["pressed"]};
            }}
            QStatusBar QToolButton#statusZoomButton:focus,
            QStatusBar QToolButton#statusZoomLabel:focus,
            QStatusBar QToolButton#statusZoomFitButton:focus {{
                border-color: {palette["accent"]};
            }}
"""


def build_main_window_stylesheet(palette: Mapping[str, str] = PALETTE) -> str:
    return "\n".join(
        (
            main_window_chrome_stylesheet(palette),
            main_window_canvas_tab_stylesheet(palette),
            main_window_scrollbar_stylesheet(palette),
            main_window_form_stylesheet(palette),
            main_window_status_stylesheet(palette),
        )
    )


MAIN_WINDOW_STYLESHEET = build_main_window_stylesheet()


__all__ = ["MAIN_WINDOW_STYLESHEET", "build_main_window_stylesheet"]

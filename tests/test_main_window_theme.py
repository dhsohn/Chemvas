from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from typing import TYPE_CHECKING

from PyQt6.QtCore import QItemSelectionModel
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from chemvas.shell.palette import PALETTE
from chemvas.shell.stylesheet import (
    MAIN_WINDOW_STYLESHEET,
    build_main_window_stylesheet,
    main_window_canvas_tab_stylesheet,
    main_window_chrome_stylesheet,
    main_window_form_stylesheet,
    main_window_scrollbar_stylesheet,
    main_window_status_stylesheet,
)
from chemvas.shell.toolbar_styles import (
    TOOLBAR_BUTTON_STYLE,
    TOOLBAR_MENU_BUTTON_STYLE,
)

if TYPE_CHECKING:
    from collections.abc import Callable


def test_stylesheet_uses_shared_palette_values() -> None:
    assert PALETTE["surface_app"] in MAIN_WINDOW_STYLESHEET
    assert PALETTE["surface_canvas"] in MAIN_WINDOW_STYLESHEET
    assert PALETTE["accent"] in MAIN_WINDOW_STYLESHEET
    assert PALETTE["danger_bg"] in MAIN_WINDOW_STYLESHEET
    assert PALETTE["danger_text"] in MAIN_WINDOW_STYLESHEET


def test_main_window_stylesheet_composes_its_sections() -> None:
    expected = "\n".join(
        (
            main_window_chrome_stylesheet(PALETTE),
            main_window_canvas_tab_stylesheet(PALETTE),
            main_window_scrollbar_stylesheet(PALETTE),
            main_window_form_stylesheet(PALETTE),
            main_window_status_stylesheet(PALETTE),
        )
    )

    assert MAIN_WINDOW_STYLESHEET == expected
    assert build_main_window_stylesheet(PALETTE) == expected
    assert "QToolBar {" in main_window_chrome_stylesheet(PALETTE)
    assert "QTabWidget#canvasTabs" in main_window_canvas_tab_stylesheet(PALETTE)
    assert "QScrollBar:horizontal" in main_window_scrollbar_stylesheet(PALETTE)
    assert "QDialog, QMessageBox" in main_window_form_stylesheet(PALETTE)
    assert "QStatusBar {" in main_window_status_stylesheet(PALETTE)


def test_toolbar_styles_keep_expected_selectors() -> None:
    assert "QToolButton:checked" in TOOLBAR_BUTTON_STYLE
    assert "QToolButton::menu-button" in TOOLBAR_MENU_BUTTON_STYLE
    assert PALETTE["checked_bg"] in TOOLBAR_BUTTON_STYLE


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication([])
    return app


def _themed[WidgetT: QWidget](
    app: QApplication, widget: WidgetT, width: int = 220, height: int = 140
) -> WidgetT:
    widget.setStyleSheet(MAIN_WINDOW_STYLESHEET)
    widget.resize(width, height)
    widget.show()
    app.processEvents()
    return widget


def _viewport_pixel(view: QAbstractItemView, x: int, y: int) -> str:
    return view.viewport().grab().toImage().pixelColor(x, y).name()


def _hex(key: str) -> str:
    return QColor(PALETTE[key]).name()


def _selection_hex(view: QAbstractItemView, app: QApplication) -> str:
    """The row colour the stylesheet promises for the window's current state."""
    app.processEvents()
    return _hex("selection_bg" if view.isActiveWindow() else "selection_inactive_bg")


def _make_list() -> QListWidget:
    view = QListWidget()
    view.addItems(["Page 1", "Page 2", "Page 3"])
    return view


def _make_tree() -> QTreeWidget:
    tree = QTreeWidget()
    tree.setColumnCount(2)
    tree.setHeaderLabels(["Structure", "Formula"])
    category = QTreeWidgetItem(tree, ["Rings"])
    for name, formula in (("Benzene", "C6H6"), ("Cyclohexane", "C6H12")):
        QTreeWidgetItem(category, [name, formula])
    tree.expandAll()
    return tree


def _activate(app: QApplication, widget: QWidget) -> None:
    widget.activateWindow()
    widget.raise_()
    app.processEvents()


def test_stylesheet_item_selection_rules_are_not_hidden_by_item_fill() -> None:
    css = main_window_form_stylesheet(PALETTE)
    item_block = css.split("QAbstractItemView::item {", 1)[1].split("}", 1)[0]

    # An opaque ``::item`` background is what hid macOS row selection.
    assert PALETTE["surface_input"] not in item_block
    assert "QAbstractItemView::item:selected {" in css
    assert "QAbstractItemView::item:selected:!active {" in css
    assert PALETTE["selection_bg"] != PALETTE["selection_inactive_bg"]
    assert PALETTE["selection_bg"] != PALETTE["surface_input"]
    assert PALETTE["selection_inactive_bg"] != PALETTE["surface_input"]


def test_list_selection_fills_the_whole_row(qapp: QApplication) -> None:
    view = _themed(qapp, _make_list())
    view.setCurrentRow(1)
    view.item(1).setSelected(True)
    _activate(qapp, view)
    expected = _selection_hex(view, qapp)

    selected_rect = view.visualItemRect(view.item(1))
    other_rect = view.visualItemRect(view.item(2))
    y = selected_rect.center().y()
    right = view.viewport().width() - 6

    # Sampled in the empty part of the row, away from the label text.
    assert _viewport_pixel(view, right, y) == expected
    assert _viewport_pixel(view, right, other_rect.center().y()) == _hex(
        "surface_input"
    )
    view.close()


@pytest.mark.parametrize("window_active", [True, False])
def test_list_selection_stays_visible_when_window_is_inactive(
    qapp: QApplication, window_active: bool
) -> None:
    view = _themed(qapp, _make_list())
    view.item(0).setSelected(True)
    other = _themed(qapp, QWidget(), 80, 60)
    _activate(qapp, view if window_active else other)

    colour = _viewport_pixel(view, view.viewport().width() - 6, 8)

    assert colour == _selection_hex(view, qapp)
    assert colour != _hex("surface_input")
    other.close()
    view.close()


def test_tree_selection_covers_branch_and_every_column(qapp: QApplication) -> None:
    tree = _themed(qapp, _make_tree(), 320, 180)
    category = tree.topLevelItem(0)
    assert category is not None
    chosen = category.child(0)
    assert chosen is not None
    chosen.setSelected(True)
    _activate(qapp, tree)
    expected = _selection_hex(tree, qapp)

    y = tree.visualItemRect(chosen).center().y()
    width = tree.viewport().width()

    assert _viewport_pixel(tree, 2, y) == expected
    assert _viewport_pixel(tree, width - 6, y) == expected
    tree.close()


def test_tree_selection_differs_from_unselected_rows(qapp: QApplication) -> None:
    tree = _themed(qapp, _make_tree(), 320, 180)
    category = tree.topLevelItem(0)
    assert category is not None
    chosen = category.child(0)
    other = category.child(1)
    assert chosen is not None
    assert other is not None
    chosen.setSelected(True)
    qapp.processEvents()
    x = tree.viewport().width() - 6

    selected = _viewport_pixel(tree, x, tree.visualItemRect(chosen).center().y())
    unselected = _viewport_pixel(tree, x, tree.visualItemRect(other).center().y())

    assert selected != unselected
    assert unselected == _hex("surface_input")
    tree.close()


def test_combo_popup_keeps_its_own_selection_colour(qapp: QApplication) -> None:
    combo = _themed(qapp, QComboBox(), 160, 32)
    combo.addItems(["72", "150", "300"])
    combo.showPopup()
    qapp.processEvents()
    view = combo.view()
    assert view is not None
    index = view.model().index(1, 0)
    selection = view.selectionModel()
    assert selection is not None
    selection.select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    qapp.processEvents()

    y = view.visualRect(index).center().y()

    assert _viewport_pixel(view, view.viewport().width() - 4, y) == _hex("checked_bg")
    combo.hidePopup()
    combo.close()


def _left_padding_pixel(widget: QWidget) -> str:
    return widget.grab().toImage().pixelColor(4, widget.height() // 2).name()


_DISABLE_WIDGETS: dict[str, Callable[[], QWidget]] = {
    "line_edit": QLineEdit,
    "combo": lambda: _named(QComboBox(), "exportDpiCombo"),
    "spin": lambda: _named(QDoubleSpinBox(), "exportWidthSpin"),
    "button": lambda: QPushButton("Export"),
}


def _named(widget: QWidget, name: str) -> QWidget:
    widget.setObjectName(name)
    return widget


@pytest.mark.parametrize("kind", sorted(_DISABLE_WIDGETS))
def test_disabled_form_controls_differ_from_enabled(
    qapp: QApplication, kind: str
) -> None:
    widget = _themed(qapp, _DISABLE_WIDGETS[kind](), 140, 34)
    enabled = _left_padding_pixel(widget)

    widget.setEnabled(False)
    qapp.processEvents()
    disabled = _left_padding_pixel(widget)

    assert enabled == _hex("surface_input")
    assert disabled == _hex("disabled_bg")
    assert disabled != enabled
    widget.close()


def test_disabled_controls_inside_dialog_still_use_disabled_look(
    qapp: QApplication,
) -> None:
    dialog = QDialog()
    layout = QHBoxLayout(dialog)
    button = QPushButton("Export")
    edit = QLineEdit()
    layout.addWidget(button)
    layout.addWidget(edit)
    _themed(qapp, dialog, 320, 80)
    button.setEnabled(False)
    edit.setEnabled(False)
    qapp.processEvents()

    assert _left_padding_pixel(button) == _hex("disabled_bg")
    assert _left_padding_pixel(edit) == _hex("disabled_bg")
    dialog.close()


def test_disabled_menu_command_has_lighter_ink(qapp: QApplication) -> None:
    menu = QMenu()
    menu.setStyleSheet(MAIN_WINDOW_STYLESHEET)
    enabled = menu.addAction("Rotate...")
    disabled = menu.addAction("Rotate...")
    disabled.setEnabled(False)
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    lightness = []
    for action in (enabled, disabled):
        # Sample identical glyphs away from the menu border, at native DPR.
        rect = menu.actionGeometry(action).adjusted(4, 2, -4, -2)
        image = menu.grab(rect).toImage()
        lightness.append(
            min(
                image.pixelColor(x, y).lightness()
                for x in range(image.width())
                for y in range(image.height())
            )
        )
    assert lightness[1] > lightness[0]

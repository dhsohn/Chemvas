"""The Help window that lists the keys."""

from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QScrollArea

from chemvas.ui.tools.chemdraw_text_shortcuts import ChemdrawTextShortcuts
from chemvas.ui.window.main_window_config import SHIFT_TOOL_HOTKEYS, TOOL_HOTKEYS
from chemvas.ui.window.main_window_shortcuts_dialog import (
    BOND_SECTION,
    KEY_RANGE,
    LABEL_SECTION,
    SHORTCUTS_TITLE,
    SPROUT_SECTION,
    TOOL_SECTION,
    ShortcutsDialog,
    key_name,
)
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def _keys(*sections):
    listed = []
    for section in sections:
        for keys, _description in section.rows:
            if KEY_RANGE in keys:
                first, last = int(keys[0]), int(keys[-1])
                listed += [str(number) for number in range(first, last + 1)]
            else:
                listed += keys
    assert len(listed) == len(set(listed))
    return set(listed)


def _menu_action(window):
    return next(
        action
        for menu in window.menuBar().actions()
        if menu.text() == "Help"
        for action in menu.menu().actions()
        if action.text() == SHORTCUTS_TITLE
    )


def _dialogs(window):
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return window.findChildren(ShortcutsDialog)


def test_every_tool_key_is_listed():
    plain = {"Space" if key == " " else key_name(key) for key in TOOL_HOTKEYS}
    shifted = {f"Shift+{key}" for key in SHIFT_TOOL_HOTKEYS}
    assert _keys(TOOL_SECTION) == plain | shifted | {"Alt+D"}


def test_every_atom_and_bond_key_is_listed():
    atom = {key_name(key) for key in ChemdrawTextShortcuts.ATOM_HOTKEYS}
    assert _keys(LABEL_SECTION, SPROUT_SECTION) == atom | {"Return"}
    # Shift+H draws the same hash bond as H.
    bond = {key_name(key) for key in ChemdrawTextShortcuts.BOND_HOTKEYS} - {"Shift+H"}
    assert _keys(BOND_SECTION) == bond


def test_help_lists_native_note_shortcuts(drawing):
    window, _canvas = drawing
    _menu_action(window).trigger()
    (dialog,) = _dialogs(window)
    labels = dialog.findChildren(QLabel)
    keys = {label.text() for label in labels if label.property("keyCap")}
    for command in (QKeySequence.StandardKey.Bold, QKeySequence.StandardKey.Italic):
        assert (
            QKeySequence(command).toString(QKeySequence.SequenceFormat.NativeText)
            in keys
        )
    assert any(label.text() == "Editing a note" for label in labels)
    dialog.close()


def test_the_help_menu_opens_one_list_that_leaves_the_drawing_usable(drawing):
    window, _canvas = drawing
    action = _menu_action(window)
    action.trigger()
    action.trigger()
    (dialog,) = _dialogs(window)
    assert dialog.isVisible()
    assert not dialog.isModal()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    # Before Qt has deleted the closed one.
    action.trigger()
    (dialog,) = _dialogs(window)
    assert dialog.isVisible()
    dialog.close()
    assert _dialogs(window) == []


def test_the_list_opens_without_scroll_bars(drawing, monkeypatch):
    window, _canvas = drawing
    screen = window.screen()
    # The offscreen screen may be smaller than the list.
    monkeypatch.setattr(type(screen), "availableSize", lambda _self: QSize(4000, 3000))
    _menu_action(window).trigger()
    (dialog,) = _dialogs(window)
    QApplication.processEvents()
    scroll = dialog.findChild(QScrollArea)
    assert scroll.horizontalScrollBar().maximum() == 0
    assert scroll.verticalScrollBar().maximum() == 0


def test_search_shortcuts_by_action_key_and_formula(drawing):
    window, _canvas = drawing
    _menu_action(window).trigger()
    (dialog,) = _dialogs(window)
    assert QTest.qWaitForWindowActive(dialog, 3000)
    field = dialog.search
    scroll = dialog.findChild(QScrollArea)

    def labels():
        return {label.text() for label in scroll.widget().findChildren(QLabel)}

    QTest.keyClicks(field, "benzene")
    assert {"Benzene ring", "Fuse benzene"} <= labels()
    assert "Double bond" not in labels()
    field.setText("5")
    assert {"Hash bond", "Fuse a ring of that size"} <= labels()
    field.setText("cf3")
    assert "CF₃" in labels()
    field.setText("no-such-key")
    assert "No matching" in scroll.widget().text()
    scroll.setFocus()
    QApplication.processEvents()
    assert scroll.hasFocus()
    QTest.keySequence(scroll, QKeySequence(QKeySequence.StandardKey.Find))
    assert field.selectedText() == "no-such-key"
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert dialog.isVisible() and not field.text()
    assert "Double bond" in labels()
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert not _dialogs(window)


def test_window_close_dismisses_filtered_shortcuts(drawing):
    window, _canvas = drawing
    _menu_action(window).trigger()
    (dialog,) = _dialogs(window)
    dialog.search.setText("rotate")
    dialog.close()
    assert not _dialogs(window)

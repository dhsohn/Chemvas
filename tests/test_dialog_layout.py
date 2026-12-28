"""Dialogs line up the same way and are ready to type into when they open."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QLocale, QRect, Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QProxyStyle,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStyle,
    QWidget,
)

from chemvas.ui.dialogs.atom_label_prompt import prompt_atom_symbol
from chemvas.ui.dialogs.dialog_layout import TrimmedDoubleSpinBox, form_rows
from chemvas.ui.dialogs.note_appearance_dialog import NoteAppearanceDialog
from chemvas.ui.scene.image_actions import ImagePropertiesDialog
from chemvas.ui.window.main_window_document_dialogs import (
    prompt_export_options,
    prompt_sheet_setup,
    prompt_zoom_percent,
)

IMAGE_STATE = {
    "x": 12.5,
    "y": -3.0,
    "width": 120.0,
    "height": 90.0,
    "lock_aspect": True,
    "opacity": 1.0,
    "pixel_width": 400,
    "pixel_height": 300,
}

NOTE_VALUES = {
    "note_box_enabled": True,
    "note_border_enabled": False,
    "note_box_color": "#ffffff",
    "note_border_color": "#333333",
    "note_box_alpha": 0.123456,
    "note_border_width": 1.0,
    "note_padding": 6.0,
    "text_line_spacing": 1.2,
}


@pytest.fixture
def window(qt_application):
    from chemvas.bootstrap.main_window import (
        build_main_window,
        initialize_main_window_document,
    )

    window = build_main_window()
    initialize_main_window_document(window)
    window.show()
    QTest.qWait(1)
    yield window
    window.close()
    window.deleteLater()


def _drive(prompt, act):
    """Run ``prompt`` and hand its open dialog to ``act`` once it is showing."""
    failures: list[BaseException] = []

    def poll() -> None:
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, QDialog):
            QTimer.singleShot(5, poll)
            return
        try:
            act(dialog)
        except BaseException as error:
            failures.append(error)
            dialog.reject()

    QTimer.singleShot(0, poll)
    result = prompt()
    if failures:
        raise failures[0]
    return result


def test_typing_in_the_zoom_dialog_replaces_the_current_percent(window):
    def act(dialog):
        spin = dialog.findChild(QSpinBox, "zoomPercentSpin")
        assert dialog.focusWidget() is spin
        QTest.keyClicks(dialog.focusWidget(), "150")
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Return)

    assert _drive(lambda: prompt_zoom_percent(window, 94), act) == 150


def test_typing_in_the_image_dialog_replaces_the_first_field(window):
    dialog = ImagePropertiesDialog(IMAGE_STATE, window)

    def act(shown):
        assert shown.focusWidget() is dialog.fields["x"]
        QTest.keyClicks(shown.focusWidget(), "40")
        shown.accept()

    _drive(dialog.exec, act)
    assert dialog.image_state() == {**IMAGE_STATE, "x": 40.0}


def test_number_is_selected_when_a_dialog_opens_on_it(qt_application):
    # macOS opens Note Appearance on a number: focus skips check boxes and buttons.
    host = QWidget()
    other, spin = QSpinBox(host), TrimmedDoubleSpinBox(host)
    spin.setValue(12.5)
    other.setFocus()
    host.show()
    assert QTest.qWaitForWindowActive(host, 5000)
    spin.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
    QTest.keyClicks(spin, "3")
    assert spin.value() == 3
    # Coming back from another window must not select what is being typed.
    other.setFocus()
    spin.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
    assert not spin.lineEdit().hasSelectedText()
    host.close()


class _MacFormStyle(QProxyStyle):
    """Ask for flush-right labels in a centred form, as the macOS style does."""

    def styleHint(self, hint, option=None, widget=None, return_data=None):
        if hint == QStyle.StyleHint.SH_FormLayoutLabelAlignment:
            return Qt.AlignmentFlag.AlignRight.value
        if hint == QStyle.StyleHint.SH_FormLayoutFormAlignment:
            return Qt.AlignmentFlag.AlignHCenter.value
        return super().styleHint(hint, option, widget, return_data)


def test_labels_start_at_the_left_on_every_platform(qt_application):
    style = _MacFormStyle()
    host = QWidget()
    host.setStyle(style)
    rows = form_rows()
    host.setLayout(rows)
    labels = [QLabel("X"), QLabel("A much longer label")]
    for label in labels:
        rows.addRow(label, QSpinBox())
    host.resize(400, 200)
    rows.activate()
    assert [label.geometry().left() for label in labels] == [0, 0]
    host.setStyle(None)


@pytest.mark.parametrize(
    ("value", "text"),
    [(120.0, "120"), (0.0, "0"), (100.0, "100"), (12.5, "12.5"), (0.0001, "0.0001")],
)
def test_trimmed_numbers_drop_only_trailing_decimals(qt_application, value, text):
    spin = TrimmedDoubleSpinBox()
    spin.setLocale(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))
    spin.setDecimals(4)
    spin.setRange(-1000, 1000)
    spin.setValue(value)
    assert spin.text() == text
    spin.interpretText()
    assert spin.value() == value


def test_trimmed_numbers_follow_a_decimal_comma(qt_application):
    spin = TrimmedDoubleSpinBox()
    spin.setLocale(QLocale(QLocale.Language.German, QLocale.Country.Germany))
    spin.setDecimals(4)
    spin.setValue(12.5)
    assert spin.text() == "12,5"
    spin.setValue(10.0)
    assert spin.text() == "10"


def test_trimmed_numbers_keep_zeros_of_whole_number_fields(qt_application):
    spin = TrimmedDoubleSpinBox()
    spin.setDecimals(0)
    spin.setRange(0, 1000)
    spin.setValue(100)
    assert spin.text() == "100"


def test_opening_and_accepting_changes_nothing(window):
    image = {**IMAGE_STATE, "x": 1.23456789, "opacity": 0.33333}
    image_dialog = ImagePropertiesDialog(image, window)
    assert _drive(image_dialog.exec, QDialog.accept) == QDialog.DialogCode.Accepted
    assert image_dialog.image_state() == image
    note_dialog = NoteAppearanceDialog(NOTE_VALUES, window)
    assert _drive(note_dialog.exec, QDialog.accept) == QDialog.DialogCode.Accepted
    assert note_dialog.appearance_values() == NOTE_VALUES


def _labelled_fields(dialog):
    form = next(form for form in dialog.findChildren(QFormLayout) if form.rowCount())
    labels, fields = [], []
    for row in range(form.rowCount()):
        label = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
        field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
        if label is not None and field is not None:
            labels.append(label.widget())
            fields.append(field.widget())
    return labels, fields


def test_fields_share_one_column(window):
    seen = []

    def act(dialog):
        labels, fields = _labelled_fields(dialog)
        assert len(fields) >= 4
        assert len({field.geometry().left() for field in fields}) == 1
        assert len({field.width() for field in fields}) == 1
        assert len({label.geometry().left() for label in labels}) == 1
        for label, field in zip(labels, fields, strict=True):
            if isinstance(label, QCheckBox):
                offset = label.geometry().center().y() - field.geometry().center().y()
                assert abs(offset) <= 1
        seen.append(dialog.windowTitle())
        dialog.reject()

    _drive(lambda: prompt_export_options(window), act)
    _drive(
        lambda: prompt_sheet_setup(
            window, current_size="A4", current_orientation="landscape"
        ),
        act,
    )
    assert seen == ["Export Figure", "Canvas Size"]


def test_export_labels_dim_with_their_fields(window):
    def act(dialog):
        labels, fields = _labelled_fields(dialog)
        for label, field in zip(labels, fields, strict=True):
            if not isinstance(label, QCheckBox):
                assert label.isEnabled() == field.isEnabled(), label.text()
        assert not dialog.findChild(QDoubleSpinBox, "exportWidthSpin").isEnabled()
        dialog.reject()

    _drive(lambda: prompt_export_options(window), act)


def test_note_rows_follow_their_check_box(window):
    dialog = NoteAppearanceDialog(NOTE_VALUES, window)
    fill = (dialog.colors["note_box_color"], dialog.numbers["note_box_alpha"])
    border = (dialog.colors["note_border_color"], dialog.numbers["note_border_width"])
    assert all(field.isEnabled() for field in fill)
    assert not any(field.isEnabled() for field in border)
    dialog.checks["note_box_enabled"].setChecked(False)
    dialog.checks["note_border_enabled"].setChecked(True)
    assert not any(field.isEnabled() for field in fill)
    assert all(field.isEnabled() for field in border)


def test_note_opacity_is_a_percentage_that_keeps_an_unedited_value(window):
    dialog = NoteAppearanceDialog({**NOTE_VALUES, "note_box_alpha": 1 / 3}, window)
    opacity = dialog.numbers["note_box_alpha"]
    assert opacity.text() == "33.3333 %"
    assert dialog.appearance_values()["note_box_alpha"] == 1 / 3
    opacity.setValue(40)
    assert dialog.appearance_values()["note_box_alpha"] == pytest.approx(0.4)


def test_atom_prompt_replaces_the_old_symbol_and_can_be_cancelled(window):
    def replace(dialog):
        assert dialog.windowTitle() == "Atom Label"
        QTest.keyClicks(dialog.focusWidget(), "OMe")
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Return)

    assert _drive(lambda: prompt_atom_symbol(window, "OH"), replace) == "OMe"
    assert _drive(lambda: prompt_atom_symbol(window, "OH"), QDialog.reject) is None


def test_export_fields_fit_their_widest_choice(window):
    window.setStyleSheet(window.styleSheet() + "QComboBox { font-size: 20px; }")

    def act(dialog):
        combo = dialog.findChild(QComboBox, "exportSizeCombo")
        assert combo.width() >= combo.sizeHint().width() > 210
        dialog.reject()

    _drive(lambda: prompt_export_options(window), act)


def test_atom_prompt_shows_the_selected_label_within_screen(window):
    label = "CH3CH2O(CH2CH2O)12CH2CH2NHCOCH3"

    def inspect(dialog):
        field = dialog.focusWidget()
        assert field.selectedText() == field.text()
        assert dialog.width() <= dialog.screen().availableGeometry().width()
        if field.text() == label:
            assert field.width() > field.fontMetrics().horizontalAdvance(label)
        dialog.accept()

    for initial in (label, label * 50):
        assert (
            _drive(lambda initial=initial: prompt_atom_symbol(window, initial), inspect)
            == initial
        )


def test_note_actions_remain_reachable_on_short_screen(window, monkeypatch):
    class ShortScreen:
        def availableGeometry(self):
            return QRect(0, 0, 640, 360)

    monkeypatch.setattr(NoteAppearanceDialog, "screen", lambda self: ShortScreen())
    dialog = NoteAppearanceDialog(NOTE_VALUES, window)

    def inspect(shown):
        scroll = shown.findChild(QScrollArea)
        buttons = shown.findChild(QDialogButtonBox)
        assert shown.height() <= 360
        assert scroll.verticalScrollBar().maximum() > 0
        assert shown.rect().contains(buttons.geometry())
        assert not scroll.isAncestorOf(buttons)
        padding = dialog.numbers["note_padding"]
        padding.setFocus()
        QTest.keyClick(padding, Qt.Key.Key_Tab)
        QApplication.processEvents()
        assert scroll.verticalScrollBar().value() > 0
        buttons.button(QDialogButtonBox.StandardButton.Ok).click()

    assert _drive(dialog.exec, inspect) == QDialog.DialogCode.Accepted
    assert dialog.appearance_values() == NOTE_VALUES


def test_short_image_dialog_keeps_ratio_and_keyboard_access(window, monkeypatch):
    class ShortScreen:
        def availableGeometry(self):
            return QRect(0, 0, 640, 300)

    monkeypatch.setattr(ImagePropertiesDialog, "screen", lambda self: ShortScreen())
    dialog = ImagePropertiesDialog(IMAGE_STATE, window)

    def inspect(shown):
        assert QTest.qWaitForWindowActive(shown, 3000)
        assert QTest.qWaitForWindowExposed(shown, 3000)
        QApplication.processEvents()
        assert shown.height() <= 300
        assert shown.focusWidget() is dialog.fields["x"]
        width = dialog.fields["width"]
        width.setFocus()
        width.selectAll()
        QTest.keyClicks(width, "240")
        QTest.keyClick(width, Qt.Key.Key_Tab)
        assert dialog.fields["height"].value() == 180
        for _ in range(3):
            if dialog.opacity.hasFocus():
                break
            QTest.keyClick(shown.focusWidget(), Qt.Key.Key_Tab)
        assert dialog.opacity.hasFocus()
        assert shown.findChild(QScrollArea).verticalScrollBar().value() > 0
        QTest.keyClick(dialog.opacity, Qt.Key.Key_Return)

    assert _drive(dialog.exec, inspect) == QDialog.DialogCode.Accepted
    assert dialog.image_state() == {**IMAGE_STATE, "width": 240, "height": 180}


def test_custom_orientation_swaps_exact_dimensions_and_can_cancel(window):
    original = (90.254321, 170.752345)

    def prompt():
        return prompt_sheet_setup(
            window,
            current_size="Custom",
            current_orientation="landscape",
            current_custom_size_mm=original,
        )

    def swap(dialog):
        button = dialog.findChild(QPushButton, "swapSheetDimensions")
        orientation = dialog.findChild(QComboBox, "sheetOrientationCombo")
        size = dialog.findChild(QComboBox, "sheetSizeCombo")
        width = dialog.findChild(QDoubleSpinBox, "sheetWidthSpin")
        height = dialog.findChild(QDoubleSpinBox, "sheetHeightSpin")
        assert button.isVisible() and not orientation.isVisible()
        assert (width.value(), height.value()) == (90.25, 170.75)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert (width.value(), height.value()) == (170.75, 90.25)
        size.setCurrentText("A4")
        assert orientation.isVisible() and not button.isVisible()
        size.setCurrentText("Custom")
        assert (width.value(), height.value()) == (170.75, 90.25)

    def cancel(dialog):
        swap(dialog)
        dialog.reject()

    def accept(dialog):
        swap(dialog)
        dialog.accept()

    assert _drive(prompt, cancel) is None
    assert _drive(prompt, accept).custom_size_mm == original[::-1]

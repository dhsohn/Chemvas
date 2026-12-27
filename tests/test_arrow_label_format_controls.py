"""Formatting controls preserve the field, cursor, undo and label limits."""

import pytest
from PyQt6.QtCore import QMimeData, Qt
from PyQt6.QtGui import QKeySequence, QTextCharFormat, QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTextEdit,
    QToolButton,
)

from chemvas.domain.document import MAX_ARROW_LABEL_CHARS
from chemvas.features.annotations import LabelRun, parse_arrow_label
from chemvas.ui.dialogs.arrow_label_dialog import prompt_arrow_labels
from chemvas.ui.dialogs.arrow_label_editor import ArrowLabelEditor


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def _run(monkeypatch, drive, above="", below=""):
    def execute(dialog):
        dialog.show()
        dialog.activateWindow()
        assert QTest.qWaitForWindowActive(dialog, 2000)
        drive(dialog)
        dialog.close()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", execute)
    parent = QDialog()
    return prompt_arrow_labels(parent, above=above, below=below)


def _field(dialog, side):
    field = dialog.findChild(QTextEdit, f"arrowLabel{side}Input")
    assert field is not None
    return field


def _button(dialog, side, control):
    button = dialog.findChild(QToolButton, f"arrowLabel{control}")
    assert button is not None
    assert button.accessibleName()
    return button


@pytest.mark.parametrize("side", ["Above", "Below"])
@pytest.mark.parametrize("control,token", [("Subscript", "_"), ("Superscript", "^")])
def test_format_selected_text_keeps_target_and_undo(
    app, monkeypatch, side, control, token
):
    def drive(dialog):
        field = _field(dialog, side)
        field.setFocus()
        field.setPlainText("K2CO3")
        cursor = field.textCursor()
        cursor.setPosition(1)
        cursor.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
        field.setTextCursor(cursor)
        field.setFocus()
        QTest.mouseClick(_button(dialog, side, control), Qt.MouseButton.LeftButton)
        assert field.toPlainText() == "K2CO3"
        assert field.textCursor().selectedText() == "2"
        assert field.hasFocus()
        other = "Below" if side == "Above" else "Above"
        assert _field(dialog, other).toPlainText() == ""
        expected = (
            QTextCharFormat.VerticalAlignment.AlignSubScript
            if token == "_"
            else QTextCharFormat.VerticalAlignment.AlignSuperScript
        )
        assert field.textCursor().charFormat().verticalAlignment() == expected
        field.undo()
        assert field.toPlainText() == "K2CO3"
        field.redo()
        assert field.toPlainText() == "K2CO3"

    result = _run(monkeypatch, drive)
    assert result[side.lower()] == f"K{token}{{2}}CO3"


@pytest.mark.parametrize("side", ["Above", "Below"])
def test_empty_cursor_script_formats_typing_and_toggle_returns_to_baseline(
    app, monkeypatch, side
):
    def drive(dialog):
        field = _field(dialog, side)
        field.setFocus()
        QTest.keyClicks(field, "K")
        QTest.mouseClick(_button(dialog, side, "Subscript"), Qt.MouseButton.LeftButton)
        assert field.textCursor().position() == 1
        QTest.keyClicks(field, "2")
        assert field.toPlainText() == "K2"
        QTest.mouseClick(_button(dialog, side, "Subscript"), Qt.MouseButton.LeftButton)
        QTest.keyClicks(field, "O")
        assert field.toPlainText() == "K2O"

    assert _run(monkeypatch, drive)[side.lower()] == "K_{2}O"


@pytest.mark.parametrize("side", ["Above", "Below"])
@pytest.mark.parametrize(
    "index,symbol", list(enumerate(("Δ", "°", "±", "‡", "→", "⇌")))
)
def test_symbols_replace_selection_in_own_field(app, monkeypatch, side, index, symbol):
    def drive(dialog):
        field = _field(dialog, side)
        field.setFocus()
        field.setPlainText("heat")
        field.selectAll()
        symbols = _button(dialog, side, "Symbols")
        menu = symbols.menu()
        symbols.setFocus()
        menu.actions()[index].trigger()
        assert field.toPlainText() == symbol
        assert field.hasFocus()
        field.undo()
        assert field.toPlainText() == "heat"

    _run(monkeypatch, drive)


@pytest.mark.parametrize("side", ["Above", "Below"])
def test_symbol_after_formula_returns_to_the_baseline(app, monkeypatch, side):
    def drive(dialog):
        field = _field(dialog, side)
        field.setFocus()
        QTest.keyClick(field, Qt.Key.Key_End)
        symbols = _button(dialog, side, "Symbols")
        symbols.setFocus()
        arrow = next(a for a in symbols.menu().actions() if a.text().startswith("→"))
        arrow.trigger()
        assert field.hasFocus()
        assert field.label_value() == "MnO_{2}→"
        field.undo()
        assert field.label_value() == "MnO_{2}"
        field.redo()
        QTest.keyClicks(field, "MnO")

    result = _run(monkeypatch, drive, **{side.lower(): "MnO_{2}"})
    assert result[side.lower()] == "MnO_{2}→MnO"


@pytest.mark.parametrize("cut", [False, True])
def test_copy_between_label_fields_preserves_scripts_as_one_edit(app, monkeypatch, cut):
    def drive(dialog):
        source, target = _field(dialog, "Above"), _field(dialog, "Below")
        source.selectAll()
        if cut:
            source.cut()
        else:
            source.copy()
        assert app.clipboard().text() == "MnO2\nΔG‡"
        target.setFocus()
        target.selectAll()
        target.paste()
        assert target.label_value() == "MnO_{2}\nΔG^{‡}"
        target.undo()
        assert target.label_value() == "EtOH"
        target.redo()
        assert target.label_value() == "MnO_{2}\nΔG^{‡}"

    try:
        result = _run(monkeypatch, drive, above="MnO_{2}\nΔG^{‡}", below="EtOH")
        assert result["above"] == ("" if cut else "MnO_{2}\nΔG^{‡}")
        assert result["below"] == "MnO_{2}\nΔG^{‡}"
    finally:
        app.clipboard().clear()


@pytest.mark.parametrize("transfer", ["copy", "cut", "external"])
@pytest.mark.parametrize("shortcut", [False, True])
def test_pasting_a_plain_digit_continues_a_formula_count(
    app, monkeypatch, transfer, shortcut
):
    def drive(dialog):
        source, target = _field(dialog, "Above"), _field(dialog, "Below")
        # Only the final digit is selected. The earlier subscript is outside it.
        source.moveCursor(QTextCursor.MoveOperation.End)
        source.moveCursor(
            QTextCursor.MoveOperation.PreviousCharacter, QTextCursor.MoveMode.KeepAnchor
        )
        if transfer == "external":
            app.clipboard().setText("0")
        elif transfer == "cut":
            source.cut()
        else:
            source.copy()
        assert app.clipboard().text() == "0"
        target.setFocus()
        target.moveCursor(QTextCursor.MoveOperation.End)
        if shortcut:
            QTest.keySequence(target, QKeySequence(QKeySequence.StandardKey.Paste))
        else:
            target.paste()
        assert target.label_value() == "MnO_{20}"
        target.undo()
        assert target.label_value() == "MnO_{2}"
        target.redo()

    try:
        result = _run(monkeypatch, drive, above="🧪 H_{2}O 0", below="MnO_{2}")
        assert result["above"] == ("🧪 H_{2}O " if transfer == "cut" else "🧪 H_{2}O 0")
        assert result["below"] == "MnO_{20}"
    finally:
        app.clipboard().clear()


def test_partial_label_copy_keeps_only_the_selected_formatting(app):
    source = ArrowLabelEditor("🧪 H_{2}O, heat")
    cursor = source.textCursor()
    cursor.setPosition(6)
    cursor.setPosition(3, QTextCursor.MoveMode.KeepAnchor)
    source.setTextCursor(cursor)
    target = ArrowLabelEditor("")
    target.insertFromMimeData(source.createMimeDataFromSelection())
    assert target.label_value() == "H_{2}O"
    external = QMimeData()
    external.setText("CO2")
    external.setHtml("CO<sup>2</sup>")
    target.selectAll()
    target.insertFromMimeData(external)
    assert target.label_value() == "CO2"


def test_partial_copy_keeps_a_scripted_line_break_before_plain_text(app):
    source = ArrowLabelEditor("k_{a\n}0")
    cursor = source.textCursor()
    cursor.setPosition(2)
    cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
    source.setTextCursor(cursor)
    target = ArrowLabelEditor("")
    target.insertFromMimeData(source.createMimeDataFromSelection())
    assert target.label_runs() == (LabelRun("\n", "sub"), LabelRun("0", "normal"))


def test_script_preserves_unicode_and_multiline_selection(app, monkeypatch):
    def drive(dialog):
        field = _field(dialog, "Above")
        field.setFocus()
        field.setPlainText("😀\nβ")
        field.selectAll()
        _button(dialog, "Above", "Superscript").click()
        assert field.toPlainText() == "😀\nβ"
        assert field.label_runs() == (LabelRun("😀\nβ", "super"),)
        assert field.textCursor().selectedText() == "😀\u2029β"
        field.undo()
        assert field.toPlainText() == "😀\nβ"

    _run(monkeypatch, drive)


@pytest.mark.parametrize("source", ["MnO_2", "MnO_{2}", "MnO^2", "MnO^{2}"])
def test_existing_script_can_switch_reset_and_undo_to_exact_source(
    app, monkeypatch, source
):
    def drive(dialog):
        field = _field(dialog, "Above")
        field.setFocus()
        assert field.toPlainText() == "MnO2"
        cursor = field.textCursor()
        cursor.setPosition(3)
        cursor.setPosition(4, QTextCursor.MoveMode.KeepAnchor)
        field.setTextCursor(cursor)
        original = "Subscript" if "_" in source else "Superscript"
        other = "Superscript" if original == "Subscript" else "Subscript"
        _button(dialog, "Above", original).click()
        assert (
            field.textCursor().charFormat().verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignNormal
        )
        _button(dialog, "Above", other).click()
        expected = (
            QTextCharFormat.VerticalAlignment.AlignSuperScript
            if other == "Superscript"
            else QTextCharFormat.VerticalAlignment.AlignSubScript
        )
        assert field.textCursor().charFormat().verticalAlignment() == expected
        field.undo()
        field.undo()
        assert field.toPlainText() == "MnO2"

    assert _run(monkeypatch, drive, above=source)["above"] == source


@pytest.mark.parametrize(
    "role,control", [("sub", "Subscript"), ("super", "Superscript")]
)
def test_formatting_unicode_multiline_persists_semantic_runs(
    app, monkeypatch, role, control
):
    def drive(dialog):
        field = _field(dialog, "Above")
        field.setFocus()
        field.setPlainText("😀\nβ")
        field.selectAll()
        _button(dialog, "Above", control).click()

    result = _run(monkeypatch, drive)
    assert parse_arrow_label(result["above"]) == (LabelRun("😀\nβ", role),)


@pytest.mark.parametrize("side", ["Above", "Below"])
def test_formatting_over_limit_blocks_ok_and_undo_recovers(app, monkeypatch, side):
    def drive(dialog):
        field = _field(dialog, side)
        field.setFocus()
        field.setPlainText("x" * MAX_ARROW_LABEL_CHARS)
        field.selectAll()
        ok = next(b for b in dialog.findChildren(QPushButton) if b.text() == "OK")
        assert ok.isEnabled()
        _button(dialog, side, "Subscript").click()
        assert not ok.isEnabled()
        assert len(field.toPlainText()) == MAX_ARROW_LABEL_CHARS
        counter = dialog.findChild(QLabel, f"arrowLabel{side}InputLimit")
        assert not counter.isHidden()
        assert "too long" in counter.text()
        field.undo()
        assert ok.isEnabled()
        assert counter.isHidden()

    _run(monkeypatch, drive)


def test_help_and_example_removed_and_field_tab_order_survives(app, monkeypatch):
    def drive(dialog):
        hint = dialog.findChild(QLabel, "arrowLabelSyntaxHelp")
        toggle = dialog.findChild(QToolButton, "arrowLabelSyntaxToggle")
        assert hint is None
        assert toggle is None
        assert len(dialog.findChildren(QToolButton)) == 4
        assert dialog.findChild(QLabel, "arrowLabelAbovePreview") is None
        assert dialog.findChild(QLabel, "arrowLabelBelowPreview") is None
        assert not any(
            label.text() == "Preview:" for label in dialog.findChildren(QLabel)
        )
        assert not any(
            "Example:" in label.text() for label in dialog.findChildren(QLabel)
        )
        above, below = _field(dialog, "Above"), _field(dialog, "Below")
        above.setFocus()
        QTest.keyClick(above, Qt.Key.Key_Tab)
        assert below.hasFocus()
        QTest.keyClick(below, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
        assert above.hasFocus()
        reachable = set()
        for _ in range(20):
            QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
            reachable.add(QApplication.focusWidget())
        for control in ("Subscript", "Superscript", "Formula", "Symbols"):
            button = _button(dialog, "Above", control)
            assert button in reachable
            assert (
                button.mapTo(dialog, button.rect().bottomLeft()).y()
                < above.mapTo(dialog, above.rect().topLeft()).y()
            )

    assert _run(monkeypatch, drive, above="A\r\nB") == {"above": "A\r\nB", "below": ""}


@pytest.mark.parametrize("undo_format", [False, True])
def test_legacy_scripted_newline_preserves_bytes_when_other_label_changes(
    app, monkeypatch, undo_format
):
    source = "k_{a\r\nb}"

    def drive(dialog):
        above = _field(dialog, "Above")
        above.setFocus()
        assert above.toPlainText() == "ka\nb"
        assert above.label_runs() == (LabelRun("k", "normal"), LabelRun("a\nb", "sub"))
        if undo_format:
            above.selectAll()
            _button(dialog, "Above", "Superscript").click()
            above.undo()
        _field(dialog, "Below").setPlainText("DMSO\nrt")

    assert _run(monkeypatch, drive, above=source) == {
        "above": source,
        "below": "DMSO\nrt",
    }


def test_shared_toolbar_tracks_last_editor_and_preserves_selected_range(
    app, monkeypatch
):
    def drive(dialog):
        above, below = _field(dialog, "Above"), _field(dialog, "Below")
        above.setPlainText("H2O")
        below.setPlainText("Fe3+")
        shared = _button(dialog, "Above", "Subscript")
        assert shared is _button(dialog, "Below", "Subscript")
        for field, start, end in ((below, 2, 4), (above, 1, 2)):
            field.setFocus()
            cursor = field.textCursor()
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            field.setTextCursor(cursor)
            selected = cursor.selectedText()
            QTest.mouseClick(shared, Qt.MouseButton.LeftButton)
            assert field.hasFocus()
            assert field.textCursor().selectedText() == selected
            assert (
                field.textCursor().charFormat().verticalAlignment()
                == QTextCharFormat.VerticalAlignment.AlignSubScript
            )
        assert above.label_runs() == (
            LabelRun("H", "normal"),
            LabelRun("2", "sub"),
            LabelRun("O", "normal"),
        )
        assert below.label_runs() == (LabelRun("Fe", "normal"), LabelRun("3+", "sub"))

    result = _run(monkeypatch, drive)
    assert result == {"above": "H_{2}O", "below": "Fe_{3+}"}


def test_shared_toolbar_defaults_to_above_editor(app, monkeypatch):
    def drive(dialog):
        button = _button(dialog, "Above", "Superscript")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        field = _field(dialog, "Above")
        assert field.hasFocus()
        QTest.keyClicks(field, "2")
        assert _field(dialog, "Below").toPlainText() == ""

    assert _run(monkeypatch, drive) == {"above": "^{2}", "below": ""}


def test_format_buttons_share_height_alignment_and_describe_themselves(
    app, monkeypatch
):
    def drive(dialog):
        buttons = [
            _button(dialog, "Above", name)
            for name in ("Subscript", "Superscript", "Formula", "Symbols")
        ]
        assert len({b.height() for b in buttons}) == 1
        assert len({b.mapTo(dialog, b.rect().topLeft()).y() for b in buttons}) == 1
        sub, sup, formula, symbols = buttons
        assert formula.text() == "H₂O"
        assert (sub.text(), sup.text()) == ("x₂", "x²")
        assert sub.width() == sup.width()
        assert symbols.text() == "Symbols"
        for button in buttons:
            assert button.toolTip()
            assert button.accessibleDescription()
            assert button.focusPolicy() == Qt.FocusPolicy.StrongFocus
        assert "subscript" in sub.toolTip().lower()
        assert "superscript" in sup.toolTip().lower()

    _run(monkeypatch, drive)


@pytest.mark.parametrize(
    "control,alignment",
    [
        ("Subscript", QTextCharFormat.VerticalAlignment.AlignSubScript),
        ("Superscript", QTextCharFormat.VerticalAlignment.AlignSuperScript),
    ],
)
def test_script_buttons_activate_from_keyboard(app, monkeypatch, control, alignment):
    def drive(dialog):
        field = _field(dialog, "Above")
        field.setFocus()
        field.setPlainText("H2O")
        cursor = field.textCursor()
        cursor.setPosition(1)
        cursor.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
        field.setTextCursor(cursor)
        button = _button(dialog, "Above", control)
        button.setFocus()
        QTest.keyClick(button, Qt.Key.Key_Space)
        assert field.hasFocus()
        assert field.textCursor().selectedText() == "2"
        assert field.textCursor().charFormat().verticalAlignment() == alignment

    _run(monkeypatch, drive)


def _button_box(dialog):
    boxes = dialog.findChildren(QDialogButtonBox)
    assert len(boxes) == 1
    return boxes[0]


def _button_roles(box):
    layout = box.layout()
    widgets = [layout.itemAt(index).widget() for index in range(layout.count())]
    return [box.buttonRole(w) for w in widgets if isinstance(w, QPushButton)]


def test_action_buttons_use_native_button_box_order_labels_and_default(
    app, monkeypatch
):
    reference = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )

    def drive(dialog):
        box = _button_box(dialog)
        assert _button_roles(box) == _button_roles(reference)
        by_text = {button.text(): button for button in box.buttons()}
        assert set(by_text) == {"OK", "Cancel"}
        assert box.buttonRole(by_text["OK"]) == QDialogButtonBox.ButtonRole.AcceptRole
        assert (
            box.buttonRole(by_text["Cancel"]) == QDialogButtonBox.ButtonRole.RejectRole
        )
        assert by_text["OK"].isDefault()
        assert not by_text["Cancel"].isDefault()
        assert _field(dialog, "Above").hasFocus()

    _run(monkeypatch, drive)


@pytest.mark.parametrize("label,expected", [("OK", 1), ("Cancel", 0)])
def test_action_buttons_accept_and_reject_the_dialog(app, monkeypatch, label, expected):
    def drive(dialog):
        button = next(b for b in _button_box(dialog).buttons() if b.text() == label)
        button.click()
        assert dialog.result() == expected

    _run(monkeypatch, drive)


def test_over_limit_label_disables_the_default_ok_button(app, monkeypatch):
    def drive(dialog):
        ok = next(b for b in _button_box(dialog).buttons() if b.text() == "OK")
        assert ok.isDefault()
        _field(dialog, "Above").setPlainText("x" * (MAX_ARROW_LABEL_CHARS + 1))
        assert not ok.isEnabled()
        ok.click()
        assert dialog.result() == 0

    _run(monkeypatch, drive)

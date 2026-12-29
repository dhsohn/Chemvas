"""Arrow-label line breaks agree across editing, native paint and documents."""

import pytest
from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtGui import QImage, QKeySequence, QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QPushButton,
    QTextEdit,
    QToolButton,
)

from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.features.annotations import LabelRun, arrow_label_html, parse_arrow_label
from chemvas.ui.canvas.graphics_items import ArrowLabelItem
from chemvas.ui.dialogs.arrow_label_dialog import prompt_arrow_labels
from tests.document_file_helpers import read_document, write_document
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize("braced", [False, True])
def test_native_label_keeps_line_breaks_and_existing_syntax(app, ending, braced):
    raw = f"DMSO, rt{ending}68%, 96% ee"
    expected = "DMSO, rt\n68%, 96% ee"
    if braced:
        raw = f"k_{{a{ending}b}} < 2"
        expected = "ka\nb < 2"
    item = ArrowLabelItem()
    item.setHtml(arrow_label_html(raw))
    item.boundingRect()
    assert item.toPlainText() == expected
    assert item.document().firstBlock().layout().lineCount() == 2
    if braced:
        assert "vertical-align:sub" in item.toHtml()
        assert "&lt;" in arrow_label_html(raw)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("K_{2}CO_{3}", "K<sub>2</sub>CO<sub>3</sub>"),
        ("k_{cat{H}}", "k<sub>cat{H</sub>}"),
        ("t\\_Bu", "t\\<sub>Bu</sub>"),
    ],
)
def test_single_line_grammar_is_unchanged(raw, expected):
    assert arrow_label_html(raw) == expected


def _buttons(dialog):
    return {button.text(): button for button in dialog.findChildren(QPushButton)}


def _drive_modal(action, drive):
    errors = []
    called = []

    def callback():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, QDialog)
            assert QTest.qWaitForWindowExposed(dialog, 2000)
            assert QTest.qWaitForWindowActive(dialog, 2000)
            QApplication.processEvents()
            called.append(True)
            drive(dialog)
        except Exception as error:
            errors.append(error)
        finally:
            if isinstance(dialog, QDialog) and dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, callback)
    result = action()
    if errors:
        raise errors[0]
    assert called == [True]
    return result


def _fields(dialog):
    above = dialog.findChild(QTextEdit, "arrowLabelAboveInput")
    below = dialog.findChild(QTextEdit, "arrowLabelBelowInput")
    assert above is not None and below is not None
    return above, below


def test_dialog_enter_tab_backtab_and_explicit_ok(drawing):
    _window, canvas = drawing

    def drive(dialog):
        above, below = _fields(dialog)
        above.setFocus()
        assert above.hasFocus(), QApplication.focusWidget()
        QTest.keyClicks(above, "K2CO3")
        QTest.keyClick(above, Qt.Key.Key_Return)
        assert dialog.isVisible()
        QTest.keyClicks(above, "DMSO")
        assert above.hasFocus(), QApplication.focusWidget()
        QTest.keyClick(above, Qt.Key.Key_Tab)
        assert below.hasFocus(), QApplication.focusWidget()
        QTest.keyClicks(below, "68%, 96% ee")
        QTest.keyClick(below, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
        assert above.hasFocus()
        assert above.label_runs() == (LabelRun("K2CO3\nDMSO", "normal"),)
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert _drive_modal(
        lambda: prompt_arrow_labels(canvas, above="", below=""), drive
    ) == {"above": "K2CO3\nDMSO", "below": "68%, 96% ee"}


def test_both_label_warnings_fit_without_moving_buttons(drawing):
    _window, canvas = drawing

    def drive(dialog):
        height = dialog.height()
        fields = _fields(dialog)
        for field in fields:
            field.setPlainText("x" * 201)
        QApplication.processEvents()
        assert not _buttons(dialog)["OK"].isEnabled()
        assert dialog.height() == height
        for field in fields:
            warning = dialog.findChild(QLabel, f"{field.objectName()}Limit")
            assert warning.isVisible()
            assert field.viewport().height() >= field.fontMetrics().lineSpacing()
            field.setPlainText("heat")
        assert _buttons(dialog)["OK"].isEnabled()
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert _drive_modal(
        lambda: prompt_arrow_labels(canvas, above="", below=""), drive
    ) == {"above": "heat", "below": "heat"}


@pytest.mark.parametrize("character,side", [("x", 0), ("😀", 1), ("\n", 1)])
def test_over_limit_input_is_retained_and_blocks_ok_until_shortened(
    drawing, character, side
):
    _window, canvas = drawing

    def drive(dialog):
        field = _fields(dialog)[side]
        raw = character * 201
        field.insertPlainText(raw)
        assert field.toPlainText() == raw
        counter = dialog.findChild(QLabel, f"{field.objectName()}Limit")
        assert "too long" in counter.text()
        assert not counter.isHidden()
        assert not _buttons(dialog)["OK"].isEnabled()
        dialog.adjustSize()
        assert dialog.height() <= dialog.screen().availableGeometry().height()
        field.setPlainText(character * 200)
        assert counter.isHidden()
        assert _buttons(dialog)["OK"].isEnabled()
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    result = _drive_modal(
        lambda: prompt_arrow_labels(canvas, above="", below=""), drive
    )
    assert result["above" if side == 0 else "below"] == character * 200


@pytest.mark.parametrize(
    "raw", ["W" * 200, "\n" * 199 + "Z"], ids=["wide", "many-lines"]
)
def test_editor_can_scroll_to_last_character(drawing, raw):
    _window, canvas = drawing

    def drive(dialog):
        above, _below = _fields(dialog)
        above.setPlainText(raw)
        above.moveCursor(QTextCursor.MoveOperation.End)
        above.ensureCursorVisible()
        QApplication.processEvents()
        assert above.verticalScrollBar().maximum() > 0
        assert above.viewport().rect().intersects(above.cursorRect())
        assert above.textCursor().position() == len(raw)
        assert dialog.height() <= dialog.screen().availableGeometry().height()
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert (
        _drive_modal(lambda: prompt_arrow_labels(canvas, above="", below=""), drive)[
            "above"
        ]
        == raw
    )


@pytest.mark.parametrize("count", [200, 201])
def test_original_crlf_counts_toward_character_limit(drawing, count):
    _window, canvas = drawing
    raw = "X" * (count - 3) + "\r\nZ"

    def drive(dialog):
        above, _below = _fields(dialog)
        assert len(above.toPlainText()) == count - 1
        counter = dialog.findChild(QLabel, "arrowLabelAboveInputLimit")
        assert counter.isHidden() == (count <= 200)
        assert _buttons(dialog)["OK"].isEnabled() == (count <= 200)
        if count > 200:
            above.setPlainText("shortened\nlabel")
            assert _buttons(dialog)["OK"].isEnabled()
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert _drive_modal(
        lambda: prompt_arrow_labels(canvas, above=raw, below=""), drive
    )["above"] == (raw if count <= 200 else "shortened\nlabel")


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize("cancel", [False, True])
def test_untouched_old_newlines_and_cancel_preserve_document_and_history(
    drawing, ending, cancel
):
    _window, canvas = drawing
    arrow = canvas.services.scene_decoration_service.add_arrow(
        QPointF(-40, 0), QPointF(40, 0), "arrow"
    )
    raw = f"DMSO, rt{ending}68%, 96% ee"
    service = canvas.services.scene_decoration_service
    assert service.set_arrow_labels(arrow, {"below": raw})
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()

    def drive(dialog):
        _above, below = _fields(dialog)
        assert below.toPlainText() == "DMSO, rt\n68%, 96% ee"
        if cancel:
            below.setPlainText("different\nlabel")
            QTest.keyClick(below, Qt.Key.Key_Escape)
        else:
            QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert not _drive_modal(
        lambda: canvas.services.scene_decoration_service.edit_arrow_labels(arrow), drive
    )
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert before["arrows"][0]["labels"]["below"] == raw
    history.verify_stack_snapshot(stacks)


@pytest.mark.parametrize("raw", ["A\nB\n", " A\r\nB ", "A\rB\r", " K_{2}\r\nCO_{3} "])
@pytest.mark.parametrize("edit_other", [False, True])
def test_loaded_label_preserves_edge_whitespace_when_only_other_side_changes(
    drawing, tmp_path, raw, edit_other
):
    _window, canvas = drawing
    canvas.services.scene_decoration_service.add_arrow(
        QPointF(-40, 0), QPointF(40, 0), "arrow"
    )
    state = canvas.services.canvas_document_session_service.snapshot_state()
    state["arrows"][0]["labels"] = {"above": raw}
    path = tmp_path / "external.cdxml"
    write_document(path, state, CANVAS_FILE_VERSION)
    documents = canvas.services.canvas_document_session_service
    documents.apply_state(read_document(path).state)
    (arrow,) = canvas.runtime_state.arrow_items()
    canvas.services.scene_decoration_service.add_arrow(
        QPointF(70, 80), QPointF(110, 80), "arrow"
    )
    history = canvas.services.history_service
    history.undo()
    assert history.can_redo()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = history.capture_stack_snapshot()

    def drive(dialog):
        if edit_other:
            _fields(dialog)[1].setPlainText("new\nlabel")
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert (
        _drive_modal(
            lambda: canvas.services.scene_decoration_service.edit_arrow_labels(arrow),
            drive,
        )
        == edit_other
    )
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert after["arrows"][0]["labels"]["above"] == raw
    if edit_other:
        assert after["arrows"][0]["labels"]["below"] == "new\nlabel"
        history.undo()
        assert (
            canvas.services.canvas_document_session_service.snapshot_state() == before
        )
        history.redo()
        assert canvas.services.canvas_document_session_service.snapshot_state() == after
    else:
        assert after == before
        history.verify_stack_snapshot(stacks)
    assert documents.save_to_file(str(path)) == []
    documents.apply_state(read_document(path).state)
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize("raw", ["\nA\n", " A\nB ", " \n\t"])
def test_new_multiline_edges_are_preserved_and_whitespace_only_removes_label(
    drawing, tmp_path, raw
):
    _window, canvas = drawing
    arrow = canvas.services.scene_decoration_service.add_arrow(
        QPointF(-40, 0), QPointF(40, 0), "arrow"
    )
    service = canvas.services.scene_decoration_service
    assert service.set_arrow_labels(arrow, {"above": "old"})
    before = canvas.services.canvas_document_session_service.snapshot_state()

    def drive(dialog):
        _fields(dialog)[0].setPlainText(raw)
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert _drive_modal(
        lambda: canvas.services.scene_decoration_service.edit_arrow_labels(arrow), drive
    )
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert after["arrows"][0].get("labels", {}) == (
        {"above": raw} if raw.strip() else {}
    )
    history = canvas.services.history_service
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    documents = canvas.services.canvas_document_session_service
    path = tmp_path / "edited.cdxml"
    assert documents.save_to_file(str(path)) == []
    documents.apply_state(read_document(path).state)
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize(
    "side, end, nearby_bond",
    [
        ("above", QPointF(60, 0), False),
        ("below", QPointF(60, 0), False),
        ("below", QPointF(0, 60), False),
        ("above", QPointF(-60, 0), True),
        ("below", QPointF(60, 0), True),
        ("below", QPointF(0, -60), True),
    ],
)
def test_double_click_edit_replaces_only_the_clicked_label(
    drawing, side, end, nearby_bond
):
    _window, canvas = drawing
    canvas.services.tool_mode_controller.set_tool("select")
    service = canvas.services.scene_decoration_service
    arrow = service.add_arrow(-end, end, "arrow")
    labels = {"above": "K_{2}CO_{3} · Δ\nTHF, 25 °C", "below": "2 h, 87%\n± 1% ee"}
    assert service.set_arrow_labels(arrow, labels)
    child = next(item for item in arrow.childItems() if item.data(1) == side)
    rect = child.sceneBoundingRect()
    point = rect.center()
    if nearby_bond:
        # The bond's pick margin overlaps the caption, but its ink does not.
        direction = 1 if point.y() > 0 else -1
        y = (rect.bottom() if direction == 1 else rect.top()) + direction * 2
        canvas.services.structure_build_service.add_bond_between_points(
            QPointF(point.x() - 20, y),
            QPointF(point.x() + 20, y),
            style="single",
            order=1,
        )
        point.setY(y - direction * 6)
        assert child.contains(child.mapFromScene(point))
        assert (
            canvas.services.selection.preferred_structure_item_at_scene_pos(point)
            is arrow
        )
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    pos = canvas.mapFromScene(point)

    def replace(dialog):
        field = dialog.focusWidget()
        assert isinstance(field, QTextEdit)
        QTest.keySequence(field, QKeySequence(QKeySequence.StandardKey.SelectAll))
        QTest.keyClicks(field, "4 h, 93%")
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    _drive_modal(
        lambda: QTest.mouseDClick(
            canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos
        ),
        replace,
    )
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    after = snapshot()
    assert after["arrows"][0]["labels"] == {**labels, side: "4 h, 93%"}
    history = canvas.services.history_service
    history.undo()
    assert snapshot() == before
    history.redo()
    assert snapshot() == after


def test_actual_arrow_double_click_multiline_export_save_reopen_and_undo(
    drawing, tmp_path
):
    _window, canvas = drawing
    canvas.services.tool_mode_controller.set_tool("arrow")
    start = canvas.mapFromScene(QPointF(-70, 0))
    end = canvas.mapFromScene(QPointF(70, 0))
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    (arrow,) = canvas.runtime_state.arrow_items()
    canvas.services.tool_mode_controller.set_tool("select")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    expected = {"above": "K2CO3\n    DMSO", "below": "68%,   96% ee\nrt"}

    def drive(dialog):
        above, below = _fields(dialog)
        above.setPlainText(expected["above"])
        above.setFocus()
        subscript = dialog.findChild(QToolButton, "arrowLabelSubscript")
        for start in (1, 4):
            cursor = above.textCursor()
            cursor.setPosition(start)
            cursor.setPosition(start + 1, QTextCursor.MoveMode.KeepAnchor)
            above.setTextCursor(cursor)
            QTest.mouseClick(subscript, Qt.MouseButton.LeftButton)
        below.setFocus()
        QTest.keyClicks(below, "68%,   96% ee")
        QTest.keyClick(below, Qt.Key.Key_Return)
        QTest.keyClicks(below, "rt")
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    _drive_modal(
        lambda: QTest.mouseDClick(
            canvas.viewport(),
            Qt.MouseButton.LeftButton,
            pos=canvas.mapFromScene(QPointF()),
        ),
        drive,
    )
    after = canvas.services.canvas_document_session_service.snapshot_state()
    labels = after["arrows"][0]["labels"]
    assert parse_arrow_label(labels["above"]) == (
        LabelRun("K", "normal"),
        LabelRun("2", "sub"),
        LabelRun("CO", "normal"),
        LabelRun("3", "sub"),
        LabelRun("\n    DMSO", "normal"),
    )
    assert labels["below"] == expected["below"]
    for child in arrow.childItems():
        assert child.toPlainText() == expected[child.data(1)]
        assert child.document().firstBlock().layout().lineCount() == 2
        if child.data(1) == "above":
            assert child.sceneBoundingRect().bottom() < 0
        else:
            assert child.sceneBoundingRect().top() > 0
    history = canvas.services.history_service
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    stacks = history.capture_stack_snapshot()
    documents = canvas.services.canvas_document_session_service
    for fmt in ("svg", "pdf", "png"):
        output = tmp_path / f"multiline.{fmt}"
        documents.export_figure(str(output), fmt=fmt, sizing="col1", dpi=300)
        assert output.stat().st_size > 0
        if fmt == "svg":
            assert b"<text" not in output.read_bytes()
        if fmt == "png":
            image = QImage(str(output))
            assert not image.isNull()
            painted_rows = [
                y
                for y in range(image.height())
                if any(
                    image.pixelColor(x, y).alpha() > 128
                    and image.pixelColor(x, y).lightness() < 128
                    for x in range(image.width())
                )
            ]
            bands = sum(
                index == 0 or y > painted_rows[index - 1] + 1
                for index, y in enumerate(painted_rows)
            )
            assert bands == 5  # Two lines above, the arrow, two lines below.
        assert canvas.services.canvas_document_session_service.snapshot_state() == after
        history.verify_stack_snapshot(stacks)
    path = tmp_path / "multiline.cdxml"
    assert documents.save_to_file(str(path)) == []
    saved = read_document(path).state
    assert saved["arrows"][0]["labels"] == after["arrows"][0]["labels"]
    documents.apply_state(saved)
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    (restored,) = canvas.runtime_state.arrow_items()
    assert {
        child.data(1): child.toPlainText() for child in restored.childItems()
    } == expected
    assert all(
        child.document().firstBlock().layout().lineCount() == 2
        for child in restored.childItems()
    )


def test_conditions_after_a_charge_survive_arrow_save_and_reopen(drawing, tmp_path):
    _, canvas = drawing
    canvas.services.tool_mode_controller.set_tool("arrow")
    view = canvas.viewport()
    start = canvas.mapFromScene(QPointF(-70, 0))
    end = canvas.mapFromScene(QPointF(70, 0))
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, end)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    canvas.services.tool_mode_controller.set_tool("select")

    def drive(dialog):
        above, _ = _fields(dialog)
        above.setFocus()
        QTest.keyClicks(above, "SO42-")
        QTest.mouseClick(
            dialog.findChild(QToolButton, "arrowLabelFormula"),
            Qt.MouseButton.LeftButton,
        )
        cursor = above.textCursor()
        cursor.setPosition(3)
        cursor.movePosition(
            QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor
        )
        above.setTextCursor(cursor)
        QTest.mouseClick(
            dialog.findChild(QToolButton, "arrowLabelSuperscript"),
            Qt.MouseButton.LeftButton,
        )
        QTest.keyClick(above, Qt.Key.Key_End)
        QTest.keyClicks(above, ", rt")
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    _drive_modal(
        lambda: QTest.mouseDClick(
            view, Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(QPointF())
        ),
        drive,
    )
    session = canvas.services.canvas_document_session_service
    path = tmp_path / "sulfate.cdxml"
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    assert session.snapshot_state()["arrows"][0]["labels"]["above"] == "SO_{4}^{2-}, rt"


@pytest.mark.parametrize(
    "initial, paste, expected",
    [
        ("", "DMSO, rt\v68%", "DMSO, rt\n68%"),
        ("H_{2}", "0\vheat", "H_{20}\nheat"),
        ("K_{2}CO_{3}", "\v\vDMSO", "K_{2}CO_{3}\n\nDMSO"),
    ],
)
def test_pasted_soft_breaks_survive_undo_and_cdxml_export(
    drawing, tmp_path, initial, paste, expected
):
    import xml.etree.ElementTree as ET

    from PyQt6.QtCore import QMimeData

    _window, canvas = drawing
    service = canvas.services.scene_decoration_service
    arrow = service.add_arrow(QPointF(-60, 0), QPointF(60, 0), "arrow")
    if initial:
        assert service.set_arrow_labels(arrow, {"above": initial})

    def drive(dialog):
        field, _ = _fields(dialog)
        field.moveCursor(QTextCursor.MoveOperation.End)
        mime = QMimeData()
        mime.setText(paste)
        field.insertFromMimeData(mime)
        assert mime.text() == paste
        assert field.label_value() == expected
        field.undo()
        assert field.label_value() == initial
        field.redo()
        assert field.label_value() == expected
        QTest.mouseClick(_buttons(dialog)["OK"], Qt.MouseButton.LeftButton)

    assert _drive_modal(lambda: service.edit_arrow_labels(arrow), drive)
    documents = canvas.services.canvas_document_session_service
    assert documents.snapshot_state()["arrows"][0]["labels"]["above"] == expected
    target = tmp_path / "soft-break.cdxml"
    documents.export_figure(str(target), fmt="cdxml", sizing="col1")
    texts = ET.fromstring(target.read_bytes()).findall("page/t")
    assert "".join("".join(t.itertext()) for t in texts) == "".join(
        run.text for run in parse_arrow_label(expected)
    ).replace("\n", "")
    assert len({t.get("p").split()[1] for t in texts}) >= 2


def test_each_invalid_field_explains_its_own_recovery(drawing, monkeypatch):
    _window, canvas = drawing

    def drive(dialog):
        above, below = _fields(dialog)
        ok = _buttons(dialog)["OK"]
        above.setPlainText("H_{2}O")
        assert "x₂" in above.accessibleDescription()
        assert not ok.isEnabled()
        with monkeypatch.context() as patch:

            def unexpected_parse():
                pytest.fail("Over-limit paste reached the storage parser")

            patch.setattr(below, "label_value", unexpected_parse)
            below.setPlainText("_x" * 5000)
        assert "10000/200" in below.accessibleDescription()
        above.setPlainText("H2O")
        assert not above.accessibleDescription()
        assert not ok.isEnabled()
        below.setPlainText("heat")
        assert not below.accessibleDescription()
        assert ok.isEnabled()
        QTest.mouseClick(ok, Qt.MouseButton.LeftButton)

    assert _drive_modal(
        lambda: prompt_arrow_labels(canvas, above="", below=""), drive
    ) == {"above": "H2O", "below": "heat"}

import time

import pytest
from PyQt6.QtCore import QEvent, QMimeData, Qt
from PyQt6.QtGui import (
    QInputMethodEvent,
    QKeyEvent,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PyQt6.QtTest import QTest

from chemvas.features.annotations import formula_count_spans
from chemvas.ui.annotations import formula_script
from chemvas.ui.annotations.formula_script import subscript_formula_counts
from chemvas.ui.dialogs.arrow_label_editor import ArrowLabelEditor

ROLES = QTextCharFormat.VerticalAlignment


@pytest.mark.parametrize(
    ("text", "counts"),
    [
        ("H2SO4", "24"),
        ("K2CO3, DMF, 80 °C", "23"),
        ("Pd2(dba)3 (5 mol%)", "23"),
        ("[Ir(cod)Cl]2", "2"),
        ("C10H21", "1021"),
        ("MgSO4·7H2O", "42"),
        ("CDCl3 or DMSO-d6", "36"),
        ("n-Bu4NF, iPr2NEt, B2pin2", "4222"),
        ("K2CO3-treated, BF3·OEt2", "2332"),
        ("NH4+ PF6- SO42- H3O+", "4643"),
        ("Fe3+ and Ca2+", ""),
        ("2Fe3+ + Sn2+ → 2Fe2+ + Sn4+", ""),
        ("2Cu2+(aq) + 4I−", ""),
        ("Fe3+와 Cu2+를 구분", ""),
        ("2Al3+와 3SO42−의 반응", "4"),
        ("[Fe(CN)6]3−와 [Ru(bpy)3]2+의 전하", "63"),
        ("2H2+O2 → 2H2O", "222"),
        ("C2H5+ and C6H12+ and (CH3)2NH2+", "25612322"),
        ("[Ru(bpy)3]2+ or [Fe(CN)6]3-", "36"),
        ("D2O, C6D6, D2 (1 atm)", "2662"),
        ("H2+Pd/C, H2+O2", "222"),
        ("Ir(ppy)3, [Rh(cod)Cl]2, Cu(OAc)2", "322"),
        ("H2+ Pd/C, (i-Pr)2NEt, (n-Bu)4NBr", "224"),
        ("1)2 equiv NaH, 2)1 equiv MeI, (ii)25 °C, (II)25 °C", ""),
        ("1H NMR of 13C", ""),
        ("Step2 at pH7, TS1, Int3, L1", ""),
        ("24 h (10 mol%)", ""),
        ("", ""),
    ],
)
def test_counts_of_formulas(text, counts):
    assert "".join(text[a:b] for a, b in formula_count_spans(text)) == counts


def test_nested_brackets_are_read_in_bounded_time():
    # Each closing bracket used to read everything inside it again.
    text = "(" * 20_000 + "Me)2" * 20_000
    started = time.perf_counter()
    formula_count_spans(text)
    assert time.perf_counter() - started < 5


def _roles(document: QTextDocument) -> str:
    probe = QTextCursor(document)
    marks = {ROLES.AlignSubScript: "_", ROLES.AlignSuperScript: "^"}
    result = ""
    for position in range(document.characterCount() - 1):
        probe.setPosition(position + 1)
        result += marks.get(probe.charFormat().verticalAlignment(), ".")
    return result


def test_whole_text_is_one_undo_step_and_keeps_superscripts(qt_application):
    document = QTextDocument("🧪 H2SO4\nSO42-")
    charge = QTextCursor(document)
    charge.setPosition(document.characterCount() - 3)
    charge.setPosition(document.characterCount() - 1, QTextCursor.MoveMode.KeepAnchor)
    superscript = QTextCharFormat()
    superscript.setVerticalAlignment(ROLES.AlignSuperScript)
    charge.mergeCharFormat(superscript)
    before = _roles(document)

    subscript_formula_counts(QTextCursor(document))
    assert _roles(document) == "...._.._..._^^"
    document.undo()
    assert _roles(document) == before


def test_only_the_selection_changes(qt_application):
    document = QTextDocument("H2O H2O")
    cursor = QTextCursor(document)
    cursor.setPosition(5)
    cursor.setPosition(7, QTextCursor.MoveMode.KeepAnchor)
    subscript_formula_counts(cursor)
    assert _roles(document) == "....._."


@pytest.mark.parametrize("reverse", [False, True])
def test_formula_button_respects_a_column_selection(qt_application, reverse):
    document = QTextDocument()
    document.setHtml(
        "<table><tr><td>K2CO3</td><td>H2O</td></tr>"
        "<tr><td>🧪 Na2SO4</td><td>CH3OH</td></tr>"
        "<tr><td>CaCl2</td><td>MgSO4</td></tr></table>"
    )
    table = document.rootFrame().childFrames()[0]
    first, last = (2, 0) if reverse else (0, 2)
    cursor = table.cellAt(first, 0).firstCursorPosition()
    cursor.setPosition(
        table.cellAt(last, 0).firstCursorPosition().position(),
        QTextCursor.MoveMode.KeepAnchor,
    )
    assert cursor.selectedTableCells() == (0, 3, 0, 1)
    before = document.toHtml()
    subscript_formula_counts(cursor)
    after = document.toHtml()
    qt_roles = _roles(document)
    for text, expected in (
        ("K2CO3", "._.._"),
        ("H2O", "..."),
        ("Na2SO4", ".._.._"),
        ("CH3OH", "....."),
        ("CaCl2", "...._"),
        ("MgSO4", "....."),
    ):
        hit = document.find(text)
        assert qt_roles[hit.selectionStart() : hit.selectionEnd()] == expected
    assert cursor.selectedTableCells() == (0, 3, 0, 1)
    document.undo()
    assert document.toHtml() == before
    document.redo()
    assert document.toHtml() == after


def test_formatting_a_short_selection_only_scans_its_paragraph(
    qt_application, monkeypatch
):
    paragraph = "🧪 C12H22O11 " * 80 + "SO42−와 Fe3+"
    document = QTextDocument("H2O\n" * 100 + paragraph + "\nK2CO3" * 100)
    cursor = document.find("42")
    scanned = []

    def count_spans(text):
        scanned.append(text)
        return formula_count_spans(text)

    monkeypatch.setattr(formula_script, "formula_count_spans", count_spans)
    subscript_formula_counts(cursor)
    assert scanned == [paragraph]
    roles = _roles(document)
    assert roles.count("_") == 1
    assert roles[cursor.selectionStart() : cursor.selectionEnd()] == "_."


def test_arrow_label_stores_the_formula_markup(qt_application):
    editor = ArrowLabelEditor("H2SO4, Ac2O")
    editor.subscript_formula_counts()
    assert editor.label_value() == "H_{2}SO_{4}, Ac_{2}O"


def test_formula_button_leaves_ionic_charges_in_korean_labels_alone(qt_application):
    text = "🧪 2Fe3+와 SO42−, [Fe(CN)6]3−를 비교"
    editor = ArrowLabelEditor(text)
    editor.subscript_formula_counts()
    expected = "🧪 2Fe3+와 SO_{4}2−, [Fe(CN)_{6}]3−를 비교"
    assert editor.label_value() == expected
    editor.undo()
    assert editor.label_value() == text
    editor.redo()
    assert editor.label_value() == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("0X", "H_{2}SO_{40}X"), ("X", "H_{2}SO_{4}X"), ("\nX", "H_{2}SO_{4}\nX")],
)
def test_text_typed_after_the_command_is_not_subscript(qt_application, typed, expected):
    editor = ArrowLabelEditor("H2SO4")
    for _repeat in range(2):
        editor.moveCursor(QTextCursor.MoveOperation.End)
        editor.subscript_formula_counts()
    for char in typed:
        if char == "\n":
            QTest.keyClick(editor, Qt.Key.Key_Return)
        else:
            QTest.keyClicks(editor, char)
    assert editor.label_value() == expected


@pytest.mark.parametrize(
    ("modifiers", "text", "expected"),
    [
        (Qt.KeyboardModifier.ControlModifier, "s", "H_{20}"),
        (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            "S",
            "H_{20}",
        ),
        # AltGr reaches Qt as Ctrl+Alt and types its character.
        (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
            "@",
            "H_{2}@0",
        ),
    ],
)
def test_only_typed_characters_end_a_formula_count(
    qt_application, monkeypatch, modifiers, text, expected
):
    if modifiers & Qt.KeyboardModifier.AltModifier:
        # Exercise Windows AltGr even on a Mac, where this chord is Cmd+Option.
        monkeypatch.setattr(formula_script, "platform", "win32")
    editor = ArrowLabelEditor("H_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_S, modifiers, text))
    QTest.keyClicks(editor, "0")
    assert editor.label_value() == expected


@pytest.mark.parametrize(
    "system,modifiers,text",
    [
        ("darwin", Qt.KeyboardModifier.AltModifier, "µ"),
        ("linux", Qt.KeyboardModifier.GroupSwitchModifier, "["),
        (
            "win32",
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
            "@",
        ),
    ],
)
@pytest.mark.parametrize("label,start", [("H_{2}", 1), ("Fe^{3+}", 2)])
def test_layout_input_resets_and_replaces_formula_script(
    qt_application, monkeypatch, system, modifiers, text, label, start
):
    monkeypatch.setattr(formula_script, "platform", system)
    editor = ArrowLabelEditor(label)
    editor.moveCursor(QTextCursor.MoveOperation.End)
    cursor = editor.textCursor()
    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Q, modifiers, text)
    assert formula_script.reset_formula_typing(cursor, event)
    assert cursor.charFormat().verticalAlignment() == ROLES.AlignNormal
    cursor.setPosition(start, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    editor.keyPressEvent(event)
    assert editor.label_value() == label[:start] + text
    editor.undo()
    assert editor.label_value() == label


@pytest.mark.parametrize(
    "system,modifiers,space",
    [
        ("darwin", Qt.KeyboardModifier.AltModifier, "\u00a0"),
        ("linux", Qt.KeyboardModifier.GroupSwitchModifier, "\u202f"),
        (
            "win32",
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
            "\u00a0",
        ),
        ("darwin", Qt.KeyboardModifier.NoModifier, "\u3000"),
    ],
)
@pytest.mark.parametrize("label,start", [("H_{2}", 1), ("Fe^{3+}", 2)])
@pytest.mark.parametrize("replace", [False, True])
def test_space_separator_ends_formula_script(
    qt_application, monkeypatch, system, modifiers, space, label, start, replace
):
    monkeypatch.setattr(formula_script, "platform", system)
    editor = ArrowLabelEditor(label)
    cursor = editor.textCursor()
    if replace:
        cursor.setPosition(start)
    cursor.movePosition(
        QTextCursor.MoveOperation.End,
        QTextCursor.MoveMode.KeepAnchor if replace else QTextCursor.MoveMode.MoveAnchor,
    )
    editor.setTextCursor(cursor)
    prefix = label[:start] if replace else label
    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, modifiers, space)
    editor.keyPressEvent(event)
    assert editor.label_value() == prefix + space
    assert editor.textCursor().charFormat().verticalAlignment() == ROLES.AlignNormal
    QTest.keyClicks(editor, "aq")
    assert editor.label_value() == prefix + space + "aq"

    # Qt may merge consecutive typing with the space, or undo it separately.
    editor.undo()
    if editor.label_value() == prefix + space:
        editor.undo()
    assert editor.label_value() == label


@pytest.mark.parametrize(
    "text", ["\x08", "\x7f", "\x13", "\r", "\n", "\t", "\u2028", "\u2029"]
)
def test_layout_controls_leave_script_intact(qt_application, monkeypatch, text):
    monkeypatch.setattr(formula_script, "platform", "darwin")
    editor = ArrowLabelEditor("H_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    cursor = editor.textCursor()
    event = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.AltModifier, text
    )
    assert not formula_script.reset_formula_typing(cursor, event)
    cursor.setPosition(1, QTextCursor.MoveMode.KeepAnchor)
    assert not formula_script.insert_formula_text(cursor, event)


@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_shortcuts_leave_formula_selection_and_typing_intact(
    qt_application, monkeypatch, system
):
    monkeypatch.setattr(formula_script, "platform", system)
    flags = Qt.KeyboardModifier
    editor = ArrowLabelEditor("H_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    cursor = editor.textCursor()
    selection = QTextCursor(cursor)
    selection.setPosition(1, QTextCursor.MoveMode.KeepAnchor)
    ctrl_alt = flags.ControlModifier | flags.AltModifier
    for modifiers in (
        flags.MetaModifier,
        flags.MetaModifier | ctrl_alt,
        flags.ControlModifier,
        ctrl_alt if system == "darwin" else flags.AltModifier,
    ):
        event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_S, modifiers, "s")
        assert not formula_script.reset_formula_typing(cursor, event)
        assert not formula_script.insert_formula_text(selection, event)
    assert cursor.charFormat().verticalAlignment() == ROLES.AlignSubScript
    assert selection.selectedText() == "2"
    assert editor.label_value() == "H_{2}"


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_only_plain_or_shifted_enter_ends_formula_script(qt_application, key):
    flags = Qt.KeyboardModifier
    editor = ArrowLabelEditor("H_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    cursor = editor.textCursor()
    for modifiers in (
        flags.ControlModifier,
        flags.AltModifier,
        flags.MetaModifier,
        flags.ControlModifier | flags.AltModifier,
        flags.GroupSwitchModifier,
    ):
        event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers, "\r")
        assert not formula_script.reset_formula_typing(cursor, event)
    assert cursor.charFormat().verticalAlignment() == ROLES.AlignSubScript
    for modifiers in (flags.KeypadModifier, flags.ShiftModifier):
        event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
        assert formula_script.reset_formula_typing(QTextCursor(cursor), event)


@pytest.mark.parametrize("separator", [", ", " ", "; ", "\n", " + ", "(s), "])
def test_extending_a_reopened_label_after_a_formula(qt_application, separator):
    editor = ArrowLabelEditor("🧪 MnO_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    if separator == "\n":
        QTest.keyClick(editor, Qt.Key.Key_Return)
    else:
        QTest.keyClicks(editor, separator)
    QTest.keyClicks(editor, "2 equiv")
    assert editor.label_value() == f"🧪 MnO_{{2}}{separator}2 equiv"


@pytest.mark.parametrize("suffix", [", 2 equiv", "\n실온", "와 반응", "0"])
def test_pasting_after_a_reopened_formula(qt_application, suffix):
    editor = ArrowLabelEditor("MnO_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    source = QMimeData()
    source.setText(suffix)
    editor.insertFromMimeData(source)
    expected = "MnO_{20}" if suffix == "0" else "MnO_{2}" + suffix
    assert editor.label_value() == expected
    editor.undo()
    assert editor.label_value() == "MnO_{2}"
    editor.redo()
    assert editor.label_value() == expected


@pytest.mark.parametrize(
    ("label", "suffix", "expected"),
    [
        ("P_{4}O_{1}", "0, 2 equiv\nTHF, 20 min", "P_{4}O_{10}, 2 equiv\nTHF, 20 min"),
        ("C_{1}", "20, rt", "C_{120}, rt"),
        ("k_{obs}", "2, rt", "k_{obs2, rt}"),
    ],
)
def test_pasting_digits_and_text_only_extends_a_formula_by_the_digits(
    qt_application, label, suffix, expected
):
    editor = ArrowLabelEditor(label)
    editor.moveCursor(QTextCursor.MoveOperation.End)
    source = QMimeData()
    source.setText(suffix)
    editor.insertFromMimeData(source)
    assert editor.label_value() == expected
    editor.undo()
    assert editor.label_value() == label
    editor.redo()
    assert editor.label_value() == expected


def test_composing_korean_after_a_formula(qt_application):
    editor = ArrowLabelEditor("🧪 MnO_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor.inputMethodEvent(QInputMethodEvent("와", []))
    assert editor.label_value() == "🧪 MnO_{2}"
    event = QInputMethodEvent()
    event.setCommitString("와 반응")
    editor.inputMethodEvent(event)
    assert editor.label_value() == "🧪 MnO_{2}와 반응"
    editor.undo()
    assert editor.label_value() == "🧪 MnO_{2}"


def test_extending_a_formula_with_the_next_element(qt_application):
    editor = ArrowLabelEditor("H_{2}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClicks(editor, "O")
    assert editor.label_value() == "H_{2}O"


@pytest.mark.parametrize("multiple", [False, True])
def test_composed_replacement_is_one_label_edit(qt_application, multiple):
    original = "Add H_{2}O"
    editor = ArrowLabelEditor(original)
    cursor = editor.textCursor()
    cursor.setPosition(7)
    cursor.setPosition(4, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    editor.inputMethodEvent(QInputMethodEvent("ㅁ", []))
    editor.inputMethodEvent(QInputMethodEvent("무", []))
    commit = QInputMethodEvent("ㅇ" if multiple else "", [])
    commit.setCommitString("물")
    editor.inputMethodEvent(commit)
    if multiple:
        last = QInputMethodEvent()
        last.setCommitString("을")
        editor.inputMethodEvent(last)
    changed = "Add 물을" if multiple else "Add 물"
    assert editor.label_value() == changed
    editor.undo()
    assert editor.label_value() == original
    editor.redo()
    assert editor.label_value() == changed


def test_cancelled_preedit_does_not_absorb_a_new_label_edit(qt_application):
    editor = ArrowLabelEditor("THF")
    editor.selectAll()
    editor.inputMethodEvent(QInputMethodEvent("ㅁ", []))
    editor.inputMethodEvent(QInputMethodEvent())
    before = editor.label_value()
    event = QInputMethodEvent()
    event.setCommitString("물")
    editor.inputMethodEvent(event)
    editor.undo()
    assert editor.label_value() == before


def test_editing_counts_and_other_scripts_keeps_their_format(qt_application):
    editor = ArrowLabelEditor("C_{1}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClicks(editor, "2")
    assert editor.label_value() == "C_{12}"
    editor = ArrowLabelEditor("k_{obs}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClicks(editor, ",1")
    assert editor.label_value() == "k_{obs,1}"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "start,method,text,expected",
    [
        (0, "key", "THF", "THF"),
        (2, "key", "OH", "K_{2}OH"),
        (2, "paste", "OH", "K_{2}OH"),
        (4, "key", "2", "K_{2}CO_{2}"),
        (4, "paste", "2, RT", "K_{2}CO_{2}, RT"),
        (4, "ime", "2, 상온", "K_{2}CO_{2}, 상온"),
        (4, "symbol", "Δ", "K_{2}COΔ"),
    ],
)
def test_replace_formula_selection(
    qt_application, reverse, start, method, text, expected
):
    original = "K_{2}CO_{3}"
    editor = ArrowLabelEditor(original)
    cursor = editor.textCursor()
    cursor.setPosition(5 if reverse else start)
    cursor.setPosition(start if reverse else 5, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    if method == "key":
        QTest.keyClicks(editor, text)
    elif method == "paste":
        source = QMimeData()
        source.setText(text)
        editor.insertFromMimeData(source)
    elif method == "ime":
        event = QInputMethodEvent()
        event.setCommitString(text)
        editor.inputMethodEvent(event)
    else:
        editor.insert_symbol(text)
    assert editor.label_value() == expected
    editor.undo()
    assert editor.label_value() == original
    editor.redo()
    assert editor.label_value() == expected


def test_replacing_a_digit_within_a_count_preserves_surrounding_scripts(qt_application):
    editor = ArrowLabelEditor("🧪 C_{12}H_{22}O_{11} + k_{obs}")
    cursor = editor.textCursor()
    cursor.setPosition(5)
    cursor.setPosition(4, QTextCursor.MoveMode.KeepAnchor)
    assert cursor.selectedText() == "1"
    editor.setTextCursor(cursor)
    QTest.keyClicks(editor, "3")
    assert editor.label_value() == "🧪 C_{32}H_{22}O_{11} + k_{obs}"


@pytest.mark.parametrize("method", ["type", "paste", "ime"])
def test_insert_missing_element_between_count_digits(qt_application, method):
    editor = ArrowLabelEditor("C_{26}")
    cursor = editor.textCursor()
    cursor.setPosition(2)
    editor.setTextCursor(cursor)
    if method == "type":
        QTest.keyClicks(editor, "H")
    elif method == "paste":
        source = QMimeData()
        source.setText("H")
        editor.insertFromMimeData(source)
    else:
        event = QInputMethodEvent()
        event.setCommitString("H")
        editor.inputMethodEvent(event)
    assert editor.label_value() == "C_{2}H_{6}"
    editor.undo()
    assert editor.label_value() == "C_{26}"
    editor.redo()
    assert editor.label_value() == "C_{2}H_{6}"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "original,replacement,expected",
    [
        ("SO_{4}^{2-}", "3-", "SO_{4}^{3-}"),
        ("NH_{4}^{+}", "-", "NH_{4}^{-}"),
        ("NH_{4}^{+} salt", "OH", "NH_{4}OH"),
    ],
)
def test_replace_charge_after_count(
    qt_application, reverse, original, replacement, expected
):
    editor = ArrowLabelEditor(original)
    cursor = editor.textCursor()
    end = len(editor.toPlainText())
    cursor.setPosition(end if reverse else 3)
    cursor.setPosition(3 if reverse else end, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    QTest.keyClicks(editor, replacement)
    assert editor.label_value() == expected
    editor.undo()
    assert editor.label_value() == original
    editor.redo()
    assert editor.label_value() == expected


@pytest.mark.parametrize("suffix", [", 실온", ", 실온\nTHF"])
def test_composed_count_and_conditions_clear_preedit(qt_application, suffix):
    editor = ArrowLabelEditor("P_{4}O_{1}")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor.inputMethodEvent(QInputMethodEvent("0", []))
    event = QInputMethodEvent()
    event.setCommitString("0" + suffix)
    editor.inputMethodEvent(event)
    assert editor.label_value() == "P_{4}O_{10}" + suffix
    assert not editor.document().begin().layout().preeditAreaText()
    editor.undo()
    assert editor.label_value() == "P_{4}O_{1}"
    editor.redo()
    assert editor.label_value() == "P_{4}O_{10}" + suffix


@pytest.mark.parametrize(
    "label", ["NH_{4}^{+}", "SO_{4}^{2−}", "Fe^{3+}", "[Fe(CN)_{6}]^{3-}"]
)
@pytest.mark.parametrize("method", ["type", "paste", "ime", "newline"])
def test_continue_after_ionic_charge(qt_application, label, method):
    editor = ArrowLabelEditor("🧪 " + label)
    editor.moveCursor(QTextCursor.MoveOperation.End)
    suffix = ", rt"
    if method == "type":
        QTest.keyClicks(editor, suffix)
    elif method == "paste":
        source = QMimeData()
        source.setText(suffix)
        editor.insertFromMimeData(source)
    elif method == "ime":
        suffix = "와 반응"
        event = QInputMethodEvent()
        event.setCommitString(suffix)
        editor.inputMethodEvent(event)
    else:
        suffix = "\n"
        QTest.keyClick(editor, Qt.Key.Key_Return)
    expected = "🧪 " + label + suffix
    assert editor.label_value() == expected
    editor.undo()
    assert editor.label_value() == "🧪 " + label
    editor.redo()
    assert editor.label_value() == expected


def test_charge_typing_keeps_repeated_signs_and_unrelated_superscripts(qt_application):
    for label, text, expected in [
        ("Fe^{+}", "+", "Fe^{++}"),
        ("x^{2}", "n", "x^{2n}"),
        ("X^{n+}", "1", "X^{n+1}"),
        ("E^{a-}", "1", "E^{a-1}"),
        ("k^{obs}", ", rt", "k^{obs, rt}"),
    ]:
        editor = ArrowLabelEditor(label)
        editor.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClicks(editor, text)
        assert editor.label_value() == expected


@pytest.mark.parametrize("label,start", [("SO_{4}^{2-}", 3), ("Fe^{3+}", 2)])
@pytest.mark.parametrize("reverse", [False, True])
def test_replace_charge_and_paste_conditions_in_one_edit(
    qt_application, label, start, reverse
):
    editor = ArrowLabelEditor(label)
    end = len(editor.toPlainText())
    cursor = editor.textCursor()
    cursor.setPosition(end if reverse else start)
    cursor.setPosition(start if reverse else end, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    source = QMimeData()
    source.setText("2+, 실온")
    editor.insertFromMimeData(source)
    expected = label.split("^")[0] + "^{2+}, 실온"
    assert editor.label_value() == expected
    editor.undo()
    assert editor.label_value() == label
    editor.redo()
    assert editor.label_value() == expected


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("method", ["type", "paste", "ime", "compose"])
@pytest.mark.parametrize(
    "label,start,end,replacement,expected",
    [
        ("Fe^{3+}", 2, 3, "2", "Fe^{2+}"),
        ("H_{2}", 1, 2, "3", "H_{3}"),
        ("SO_{4}^{2-}", 3, 5, "3-", "SO_{4}^{3-}"),
        ("Fe^{3+}", 0, 4, "THF", "THF"),
        ("NH_{4}^{+}", 0, 4, "THF", "THF"),
        ("SO_{4}^{2−}", 0, 5, "THF", "THF"),
    ],
)
def test_replace_ion_or_charge_magnitude(
    qt_application, reverse, method, label, start, end, replacement, expected
):
    editor = ArrowLabelEditor(label)
    cursor = editor.textCursor()
    cursor.setPosition(end if reverse else start)
    cursor.setPosition(start if reverse else end, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    if method == "type":
        QTest.keyClicks(editor, replacement)
    elif method == "paste":
        source = QMimeData()
        source.setText(replacement)
        editor.insertFromMimeData(source)
    else:
        if method == "compose":
            editor.inputMethodEvent(QInputMethodEvent(replacement[:1], []))
            editor.inputMethodEvent(QInputMethodEvent(replacement, []))
        event = QInputMethodEvent()
        event.setCommitString(replacement)
        editor.inputMethodEvent(event)
    assert editor.label_value() == expected
    assert not editor.textCursor().block().layout().preeditAreaText()
    editor.undo()
    assert editor.label_value() == label
    editor.redo()
    assert editor.label_value() == expected


def test_cancelled_charge_preedit_does_not_raise_later_input(qt_application):
    editor = ArrowLabelEditor("Fe^{3+}")
    cursor = editor.textCursor()
    cursor.setPosition(2)
    cursor.setPosition(3, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    editor.inputMethodEvent(QInputMethodEvent("2", []))
    editor.inputMethodEvent(QInputMethodEvent())
    editor.moveCursor(QTextCursor.MoveOperation.Start)
    commit = QInputMethodEvent()
    commit.setCommitString("2")
    editor.inputMethodEvent(commit)
    assert editor.label_value().startswith("2Fe")


@pytest.mark.parametrize("method", ["paste", "ime"])
@pytest.mark.parametrize("label,sign", [("Fe^{3+}", "+"), ("SO_{4}^{2−}", "−")])
def test_restore_charge_sign_with_conditions(qt_application, label, sign, method):
    original = "🧪 " + label
    editor = ArrowLabelEditor(original)
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    deleted = editor.label_value()
    suffix = ", 실온\nTHF"
    if method == "paste":
        source = QMimeData()
        source.setText(sign + suffix)
        editor.insertFromMimeData(source)
    else:
        editor.inputMethodEvent(QInputMethodEvent(sign, []))
        event = QInputMethodEvent()
        event.setCommitString(sign + suffix)
        editor.inputMethodEvent(event)
    assert not editor.document().begin().layout().preeditAreaText()
    assert editor.label_value() == original + suffix
    editor.undo()
    assert editor.label_value() == deleted
    editor.undo()
    assert editor.label_value() == original
    editor.redo()
    editor.redo()
    assert editor.label_value() == original + suffix


@pytest.mark.parametrize(
    "label,text,expected",
    [
        ("Fe", "3+, rt", "Fe^{3+}, rt"),
        ("NH_{4}", "+, rt", "NH_{4}^{+}, rt"),
        ("X^{n}", "+1", "X^{n+1}"),
        ("k^{obs}", "+, rt", "k^{obs+, rt}"),
    ],
)
def test_paste_into_superscript_mode(qt_application, label, text, expected):
    editor = ArrowLabelEditor(label)
    editor.moveCursor(QTextCursor.MoveOperation.End)
    if editor.currentCharFormat().verticalAlignment() != ROLES.AlignSuperScript:
        editor.toggle_script("super")
    source = QMimeData()
    source.setText(text)
    editor.insertFromMimeData(source)
    assert editor.label_value() == expected

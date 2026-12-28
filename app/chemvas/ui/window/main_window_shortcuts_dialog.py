"""The Help window that lists the keys no menu shows."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from chemvas.ui.dialogs.dialog_layout import (
    DIALOG_MARGIN,
    dialog_column,
    secondary_label,
)
from chemvas.ui.tools.chemdraw_text_shortcuts import ChemdrawTextShortcuts
from chemvas.ui.window.main_window_config import DELETE_KEY

if TYPE_CHECKING:
    from collections.abc import Iterable

SHORTCUTS_TITLE = "Keyboard Shortcuts"
_COLUMN_GAP = 28
# Labels show their numbers the way the drawing does.
_SUBSCRIPTS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

# Between two keys: every key from the first to the second.
KEY_RANGE = "–"

# One row: the keys that do the same thing, and what they do.
Row = tuple[tuple[str, ...], str]


@dataclass(frozen=True)
class ShortcutSection:
    title: str
    rows: tuple[Row, ...]
    # Long lists are set in this many columns under one title.
    columns: int = 1


def key_name(text: str) -> str:
    """The key that types ``text`` on the canvas, as a portable key sequence."""
    return f"Shift+{text}" if text.isalpha() and text.isupper() else text.upper()


def _label_rows() -> tuple[Row, ...]:
    keys: dict[str, list[str]] = {}
    for text, label in ChemdrawTextShortcuts.LABEL_HOTKEYS.items():
        keys.setdefault(label, []).append(key_name(text))
    return tuple(
        (tuple(keys[label]), label.translate(_SUBSCRIPTS))
        for label in sorted(keys, key=str.casefold)
    )


TOOL_SECTION = ShortcutSection(
    "Tools",
    (
        (("Space",), "Select"),
        (("X",), "Bond"),
        (("J",), "Benzene ring"),
        (("A",), "Atom"),
        (("E",), "Arrow"),
        (("T",), "Text"),
        (("Shift+T",), "Brackets"),
        (("Shift+E",), "Mark"),
        (("Shift+G",), "Orbital"),
        (("Alt+D",), "Perspective"),
    ),
)
SELECTION_SECTION = ShortcutSection(
    "Selection",
    (
        (("Shift+Left", "Shift+Right"), "Move sideways"),
        (("Shift+Up", "Shift+Down"), "Move up or down"),
        (("Alt+Up", "Alt+Down"), "Rotate by 15°"),
        (("Alt+Left", "Alt+Right"), "Rotate by 1°"),
        ((DELETE_KEY,), "Delete"),
    ),
)
NOTE_SECTION = ShortcutSection(
    "Editing a note",
    (
        (("Ctrl+B",), "Bold"),
        (("Ctrl+I",), "Italic"),
    ),
    2,
)
LABEL_SECTION = ShortcutSection("Pointer on an atom: label", _label_rows(), 2)
SPROUT_SECTION = ShortcutSection(
    "Pointer on an atom: add",
    (
        (("1",), "Single bond"),
        (("0",), "Single bond, 60° steps"),
        (("8",), "Double bond"),
        (("Z",), "Triple bond"),
        (("4",), "Wedge bond"),
        (("5",), "Hash bond"),
        (("9",), "Two methyl groups"),
        (("2",), "Acetyl group"),
        (("3", "A"), "Benzene ring"),
        (("V",), "3-membered ring"),
        (("U",), "4-membered ring"),
        (("7",), "5-membered ring"),
        (("6",), "6-membered ring"),
        (("+", "-"), "Charge"),
        (("Return",), "Type a label"),
    ),
)
BOND_SECTION = ShortcutSection(
    "Pointer on a bond",
    (
        (("1",), "Single"),
        (("2",), "Double"),
        (("3",), "Triple"),
        (("W",), "Wedge"),
        (("H",), "Hash"),
        (("B",), "Bold"),
        (("Shift+B",), "Bold double"),
        (("D",), "Dotted"),
        (("Shift+D",), "Dotted double"),
        (("L",), "Move second line inward"),
        (("C",), "Center double bond"),
        (("R",), "Move second line outward"),
        (("A",), "Fuse benzene"),
        (("4", KEY_RANGE, "8"), "Fuse a ring of that size"),
        (("9",), "Fuse a chair"),
        (("0",), "Fuse a mirrored chair"),
    ),
)
# Sections side by side; those in one group are stacked.
SHORTCUT_COLUMNS = (
    (TOOL_SECTION, SELECTION_SECTION),
    (LABEL_SECTION,),
    (SPROUT_SECTION, NOTE_SECTION),
    (BOND_SECTION,),
)


def _key_caps(keys: Iterable[str]) -> QHBoxLayout:
    caps = QHBoxLayout()
    caps.setSpacing(3)
    for key in keys:
        if key == KEY_RANGE:
            caps.addWidget(QLabel(key))
            continue
        shown = QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)
        cap = QLabel(shown)
        cap.setProperty("keyCap", True)
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caps.addWidget(cap)
    caps.addStretch(1)
    return caps


def _section_widget(section: ShortcutSection) -> QWidget:
    widget = QWidget()
    column = QVBoxLayout(widget)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(8)
    title = QLabel(section.title)
    title.setProperty("sectionTitle", True)
    column.addWidget(title)
    grid = QGridLayout()
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(5)
    per_column = -(-len(section.rows) // section.columns)
    for index, (keys, description) in enumerate(section.rows):
        side, row = divmod(index, per_column)
        # A third grid column keeps two lists apart.
        grid.addLayout(_key_caps(keys), row, side * 3)
        grid.addWidget(QLabel(description), row, side * 3 + 1)
        grid.setColumnStretch(side * 3 + 1, 1)
        if side:
            grid.setColumnMinimumWidth(side * 3 - 1, 10)
    column.addLayout(grid)
    return widget


def _matches(row: Row, title: str, query: str) -> bool:
    keys, description = row
    native = [
        QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)
        for key in keys
    ]
    if KEY_RANGE in keys:
        native.extend(str(n) for n in range(int(keys[0]), int(keys[-1]) + 1))
    terms = [*keys, *native, description]
    if len(query) == 1:
        return any(query == term.casefold() for term in terms)
    text = unicodedata.normalize("NFKC", " ".join([title, *terms])).casefold()
    return all(word in text for word in query.split())


def _shortcut_content(text: str) -> QWidget:
    query = unicodedata.normalize("NFKC", text.strip()).casefold()
    groups: tuple[tuple[ShortcutSection, ...], ...] = SHORTCUT_COLUMNS
    if query:
        matches = []
        for group in SHORTCUT_COLUMNS:
            for section in group:
                rows = tuple(
                    row for row in section.rows if _matches(row, section.title, query)
                )
                if rows:
                    matches.append(ShortcutSection(section.title, rows))
        if not matches:
            return secondary_label("No matching shortcuts. Try another key or action.")
        groups = (tuple(matches),)
    content = QWidget()
    content.setObjectName("shortcutsContent")
    columns = QHBoxLayout(content)
    columns.setContentsMargins(0, 0, 0, 0)
    columns.setSpacing(_COLUMN_GAP)
    for sections in groups:
        stack = QVBoxLayout()
        stack.setSpacing(18)
        for section in sections:
            stack.addWidget(_section_widget(section))
        stack.addStretch(1)
        columns.addLayout(stack)

    return content


class ShortcutsDialog(QDialog):
    """Stays open beside the drawing, so the keys can be tried at once."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("keyboardShortcutsDialog")
        self.setWindowTitle(SHORTCUTS_TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search keys or actions")
        self.search.setAccessibleName("Search keyboard shortcuts")
        self.search.setClearButtonEnabled(True)
        content = _shortcut_content("")
        scroll = QScrollArea()
        scroll.setObjectName("shortcutsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        layout = dialog_column(self)
        layout.addWidget(self.search)
        layout.addWidget(scroll, 1)

        clear = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        clear.setEnabled(False)
        clear.activated.connect(self.search.clear)
        clear.activated.connect(self.search.setFocus)

        def filter_list(text: str) -> None:
            clear.setEnabled(bool(text))
            scroll.setWidget(_shortcut_content(text))
            for bar in (scroll.horizontalScrollBar(), scroll.verticalScrollBar()):
                if bar is not None:
                    bar.setValue(0)

        self.search.textChanged.connect(filter_list)
        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.activated.connect(self.search.setFocus)
        find.activated.connect(self.search.selectAll)
        self.search.setFocus()
        layout.addWidget(
            secondary_label(
                "Atom and bond keys act on what the pointer is on. "
                "Over an empty part of the page, the same keys choose tools. "
                "The menus show the other keys."
            )
        )
        # The sizes below count only once every label has its style.
        self.ensurePolished()
        for label in self.findChildren(QLabel):
            label.ensurePolished()
        for inner in content.findChildren(QLayout):
            inner.invalidate()
        wanted = content.sizeHint() + QSize(2 * DIALOG_MARGIN, 0)
        wanted.setHeight(
            layout.sizeHint().height() - scroll.sizeHint().height() + wanted.height()
        )
        screen = parent.screen()
        if screen is not None:
            wanted = wanted.boundedTo(screen.availableSize() * 0.9)
        self.resize(wanted)


def show_shortcuts_dialog(window: QWidget) -> None:
    """Open the list, or bring the open one forward."""
    # A list just closed is hidden at once but deleted a little later.
    open_lists = (
        dialog
        for dialog in window.findChildren(ShortcutsDialog)
        if not dialog.isHidden()
    )
    dialog = next(open_lists, None) or ShortcutsDialog(window)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


__all__ = [
    "KEY_RANGE",
    "SHORTCUTS_TITLE",
    "SHORTCUT_COLUMNS",
    "ShortcutSection",
    "ShortcutsDialog",
    "key_name",
    "show_shortcuts_dialog",
]

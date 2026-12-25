from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QIcon, QPainter
from PyQt6.QtWidgets import QToolButton

if TYPE_CHECKING:
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QMouseEvent, QPaintEvent
    from PyQt6.QtWidgets import QWidget


def _chevron_icon(direction: str) -> QIcon:
    icons = Path(__file__).resolve().parents[1] / "assets" / "icon"
    icon = QIcon(str(icons / f"chevron-{direction}.svg"))
    icon.addFile(
        str(icons / f"chevron-{direction}-disabled.svg"), QSize(), QIcon.Mode.Disabled
    )
    return icon


class ActionToolButton(QToolButton):
    """Apply Qt's accessibility toggle like a click.

    ``QAccessibleButton`` toggles a checkable button with the non-virtual
    ``toggle()``, which only calls ``setChecked()``. Every click path (mouse,
    Space, ``click()``) and a button group's exclusivity go through
    ``nextCheckState()`` instead.
    """

    _in_next_check_state = False

    @override
    def nextCheckState(self) -> None:
        self._in_next_check_state = True
        try:
            super().nextCheckState()
        finally:
            self._in_next_check_state = False

    @override
    def checkStateSet(self) -> None:
        action = self.defaultAction()
        if (
            self._in_next_check_state
            or self.signalsBlocked()
            or not self.isEnabled()
            or (action is not None and action.isChecked() == self.isChecked())
        ):
            super().checkStateSet()
            return
        if action is None:
            super().checkStateSet()
            self.clicked.emit(self.isChecked())
            return
        action.trigger()
        if self.isChecked() != action.isChecked():
            # The active action of an exclusive group stays checked.
            self.setChecked(action.isChecked())


class ArrowButton(QToolButton):
    def __init__(self, direction: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(_chevron_icon(direction))
        self.setIconSize(QSize(12, 12))


class CornerMenuButton(ActionToolButton):
    """A button that shows a chevron at its right edge for its menu."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._menu_chevron = _chevron_icon("down")

    def _chevron_rect(self) -> QRect:
        return QRect(self.width() - 11, (self.height() - 10) // 2, 10, 10)

    @override
    def paintEvent(self, event: QPaintEvent | None) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        self._menu_chevron.paint(
            painter,
            self._chevron_rect(),
            Qt.AlignmentFlag.AlignCenter,
            QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled,
        )


class CornerMenuToolButton(CornerMenuButton):
    """A button with its text under the icon and a chevron beside that text.

    Only the corner from the chevron outwards opens the menu; clicking anywhere
    else triggers the default action (e.g. selecting the tool)."""

    _LABEL_CENTER_FROM_BOTTOM = 10

    @override
    def _chevron_rect(self) -> QRect:
        left = (self.width() + self._label_width()) // 2 + 2
        if left > self.width() - 11:
            # No room beside the label: keep to the corner below it.
            return QRect(self.width() - 11, self.height() - 10, 10, 10)
        return QRect(left, self.height() - self._LABEL_CENTER_FROM_BOTTOM - 5, 10, 10)

    def _label_width(self) -> int:
        return self.fontMetrics().horizontalAdvance(self.text())

    @override
    def sizeHint(self) -> QSize:
        # The label is centred, so the chevron's room is needed on both sides.
        hint = super().sizeHint()
        return hint.expandedTo(QSize(self._label_width() + 2 * 13, 0))

    def _is_in_corner(self, pos: QPoint) -> bool:
        chevron = self._chevron_rect()
        return pos.x() >= chevron.left() - 2 and pos.y() >= chevron.top() - 3

    @override
    def mousePressEvent(self, event: QMouseEvent | None) -> None:
        if (
            event is not None
            and self.menu() is not None
            and (
                event.button() == Qt.MouseButton.RightButton
                or self._is_in_corner(event.position().toPoint())
            )
        ):
            self.showMenu()
            event.accept()
            return
        super().mousePressEvent(event)


__all__ = [
    "ActionToolButton",
    "ArrowButton",
    "CornerMenuButton",
    "CornerMenuToolButton",
]

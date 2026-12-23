"""Insert a named structure template through the canvas paste path.

A template becomes an ordinary Chemvas selection payload, so insertion shares
paste's native-document guard, one-step history and selection of the result.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.domain.structure_templates import (
    TEMPLATE_CATEGORIES,
    StructureTemplate,
    structure_template,
    templates_in_category,
)
from chemvas.ui.canvas.canvas_format_access import clipboard_selection_version_for
from chemvas.ui.scene.scene_clipboard_logic import CLIPBOARD_SELECTION_FORMAT
from chemvas.ui.scene.scene_clipboard_transaction_logic import (
    clipboard_paste_offset,
    selection_payload_json,
)
from chemvas.ui.window.main_window_ports import active_canvas_or_none_for_window

if TYPE_CHECKING:
    from chemvas.ui.window.main_window_like import MainWindowLike

STRUCTURE_TEMPLATE_TITLE = "Insert Structure Template"
_BOND_STYLES = {1: "single", 2: "double"}
_TEMPLATE_KEY_ROLE = Qt.ItemDataRole.UserRole


def structure_template_payload(
    template: StructureTemplate,
    *,
    center: tuple[float, float],
    bond_length: float,
    version: int,
) -> dict:
    """Selection payload with the template's bounding box centred on ``center``."""
    left, top, right, bottom = template.bounds()
    middle_x = (left + right) / 2.0
    middle_y = (top + bottom) / 2.0
    payload = {
        "format": CLIPBOARD_SELECTION_FORMAT,
        "version": version,
        "atoms": [
            {
                "id": atom_id,
                "element": atom.element,
                "x": center[0] + (atom.x - middle_x) * bond_length,
                "y": center[1] + (atom.y - middle_y) * bond_length,
                "color": "#000000",
                "explicit_label": False,
            }
            for atom_id, atom in enumerate(template.atoms)
        ],
        "bonds": [
            {
                "a": bond.a,
                "b": bond.b,
                "order": bond.order,
                "style": _BOND_STYLES[bond.order],
                "color": "#000000",
            }
            for bond in template.bonds
        ],
        "rings": [],
        "marks": [],
        "scene_items": [],
    }
    if not validate_clipboard_selection_payload(payload):
        raise ValueError(f"The {template.name} template is not a valid structure.")
    return payload


def viewport_center_for(canvas) -> tuple[float, float]:
    center = canvas.mapToScene(canvas.viewport().rect()).boundingRect().center()
    return center.x(), center.y()


def insert_structure_template(
    canvas,
    template: StructureTemplate,
    *,
    center: tuple[float, float] | None = None,
) -> bool:
    """Insert ``template`` centred on ``center`` (default: the visible view).

    The paste path shifts content by its cascade offset; the first insertion
    is pre-shifted by that offset so it lands centred, while repeating the same
    insertion still cascades instead of stacking on the previous copy.
    """
    bond_length = float(canvas.renderer.style.bond_length_px)
    target_x, target_y = viewport_center_for(canvas) if center is None else center
    offset_x, offset_y = clipboard_paste_offset(1, bond_length)
    payload = structure_template_payload(
        template,
        center=(target_x - offset_x, target_y - offset_y),
        bond_length=bond_length,
        version=clipboard_selection_version_for(canvas),
    )
    payload_json = selection_payload_json(payload)
    controller = canvas.services.scene_clipboard_controller
    inserted = controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, payload_json)
    )
    if inserted:
        # The pasted atoms are selected; the select tool lets the user drag them.
        canvas.services.tool_mode_controller.set_tool("select")
    return bool(inserted)


class StructureTemplateDialog(QDialog):
    """Choose one template from the categorized library."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(STRUCTURE_TEMPLATE_TITLE)
        layout = QVBoxLayout(self)
        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Structure", "Formula"])
        for category in TEMPLATE_CATEGORIES:
            category_item = QTreeWidgetItem(self.tree, [category])
            # Category rows group the list; only templates can be chosen.
            category_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for template in templates_in_category(category):
                item = QTreeWidgetItem(category_item, [template.name, template.formula])
                item.setData(0, _TEMPLATE_KEY_ROLE, template.key)
        self.tree.expandAll()
        self.tree.resizeColumnToContents(0)
        self.tree.itemSelectionChanged.connect(self._sync_accept_button)
        self.tree.itemDoubleClicked.connect(
            lambda _item, _column: self._accept_selection()
        )
        layout.addWidget(self.tree)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.buttons.accepted.connect(self._accept_selection)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.resize(460, 520)
        self._sync_accept_button()

    def _accept_button(self) -> QPushButton:
        button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if button is None:
            raise RuntimeError("Structure template dialog has no OK button.")
        return button

    def _sync_accept_button(self) -> None:
        self._accept_button().setEnabled(self.selected_template() is not None)

    def _accept_selection(self) -> None:
        if self.selected_template() is not None:
            self.accept()

    def selected_template(self) -> StructureTemplate | None:
        for item in self.tree.selectedItems():
            key = item.data(0, _TEMPLATE_KEY_ROLE)
            if isinstance(key, str):
                return structure_template(key)
        return None

    def select_template(self, key: str) -> bool:
        """Select the row for ``key``; ``False`` when no such template is listed."""
        for index in range(self.tree.topLevelItemCount()):
            category_item = self.tree.topLevelItem(index)
            if category_item is None:
                continue
            for child_index in range(category_item.childCount()):
                item = category_item.child(child_index)
                if item is not None and item.data(0, _TEMPLATE_KEY_ROLE) == key:
                    self.tree.setCurrentItem(item)
                    return True
        return False


def insert_structure_template_for_window(window: MainWindowLike) -> None:
    canvas = active_canvas_or_none_for_window(window)
    if canvas is None:
        return
    dialog = StructureTemplateDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    template = dialog.selected_template()
    if template is None:
        return
    canvas.services.tool_controller.prepare_for_document_edit()
    try:
        insert_structure_template(canvas, template)
    except ValueError as error:
        QMessageBox.warning(window, STRUCTURE_TEMPLATE_TITLE, str(error))


__all__ = [
    "STRUCTURE_TEMPLATE_TITLE",
    "StructureTemplateDialog",
    "insert_structure_template",
    "insert_structure_template_for_window",
    "structure_template_payload",
    "viewport_center_for",
]

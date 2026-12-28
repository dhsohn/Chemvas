from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING, cast

from PyQt6.QtCore import QBuffer, QIODevice, QMimeData, QRectF, QSignalBlocker
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from chemvas.core.history import CompositeCommand
from chemvas.domain.document import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_PIXELS,
    image_state_from_bytes,
    validate_image_collection_budget,
    validate_image_state,
)
from chemvas.domain.document.images import image_to_state, inserted_image_box
from chemvas.features.export import open_error_message
from chemvas.ui.annotations.projections import resolve_projection
from chemvas.ui.canvas.canvas_document_state import document_item_lists_for
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for
from chemvas.ui.dialogs.action_prompt import wait_cursor
from chemvas.ui.dialogs.dialog_layout import (
    TrimmedDoubleSpinBox,
    align_checkbox,
    dialog_column,
    focus_for_typing,
    form_rows,
    secondary_label,
)
from chemvas.ui.history.history_commands import (
    AddSceneItemsCommand,
    RestorePastedSelectionCommand,
    UpdateSceneItemCommand,
)
from chemvas.ui.molecule.native_edit_guard import guarded_native_edit
from chemvas.ui.scene.scene_clipboard_transaction_logic import (
    clipboard_paste_offset,
    keyboard_paste_origin,
    paste_origin,
)
from chemvas.ui.window.main_window_config import IMAGE_PROPERTIES_SPEC
from chemvas.ui.window.main_window_ports import active_canvas_for_window

if TYPE_CHECKING:
    from chemvas.ui.annotations.items import ImageItem
    from chemvas.ui.window.main_window_like import MainWindowLike


def image_bytes_from_mime(mime: QMimeData) -> bytes | None:
    """Prefer encoded originals; native bitmap clipboards are embedded as PNG."""
    for mime_type in ("image/png", "image/jpeg"):
        if mime.hasFormat(mime_type):
            data = mime.data(mime_type)
            if data.size() > MAX_IMAGE_BYTES:
                raise ValueError("The clipboard image exceeds the 16 MiB limit.")
            return data.data()
    if not mime.hasImage():
        return None
    image = mime.imageData()
    if isinstance(image, QPixmap):
        if image.width() * image.height() > MAX_IMAGE_PIXELS:
            raise ValueError("The clipboard image exceeds the 25 million pixel limit.")
        image = image.toImage()
    if not isinstance(image, QImage) or image.isNull():
        raise ValueError("The clipboard does not contain a readable image.")
    if image.width() * image.height() > MAX_IMAGE_PIXELS:
        raise ValueError("The clipboard image exceeds the 25 million pixel limit.")
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise ValueError("Could not read the clipboard image.")
    try:
        if not image.save(buffer, "PNG"):
            raise ValueError("Could not encode the clipboard image as PNG.")
        if buffer.size() > MAX_IMAGE_BYTES:
            raise ValueError("The clipboard image exceeds the 16 MiB limit.")
        return buffer.data().data()
    finally:
        buffer.close()


def insert_image_bytes(
    canvas,
    data: bytes,
    *,
    center: tuple[float, float] | None = None,
    from_clipboard: bool = False,
) -> ImageItem | None:
    """Insert an image; None when a native document could not save it."""
    state = image_state_from_bytes(data)
    viewport = canvas.viewport()
    visible = canvas.mapToScene(viewport.rect()).boundingRect()
    sheet = sheet_rect_for(canvas)
    x, y, width, height = inserted_image_box(
        float(cast("float", state["width"])),
        float(cast("float", state["height"])),
        visible.getRect(),
        sheet.getRect(),
    )
    existing = canvas.runtime_state.image_state.snapshot(image_to_state)
    if center is not None:
        x, y = paste_origin(center, width, height, sheet)
    elif from_clipboard and existing:
        # Use live positions so Undo and moving an image free its old spot.
        occupied = {(round(item["x"], 3), round(item["y"], 3)) for item in existing}
        frame = QRectF(x, y, width, height)
        for count in range(1, len(occupied) + 1):
            if (round(x, 3), round(y, 3)) not in occupied:
                break
            dx, dy = clipboard_paste_offset(count, canvas.renderer.style.bond_length_px)
            x, y = keyboard_paste_origin(
                frame.translated(dx, dy), sheet, dx=dx, dy=dy, count=count
            )
    state.update(width=width, height=height, x=x, y=y)
    # Incoming bytes were validated above; existing live sources were validated
    # when their ImageItems were constructed and cannot be replaced in-place.
    validate_image_collection_budget([*existing, state])
    history = canvas.services.history_service
    with guarded_native_edit(
        canvas, "image", history_service=history, check_stacking=True
    ) as edit:
        command = AddSceneItemsCommand([state])
        command.redo(history.operations)
        item = resolve_projection(canvas, command.item_ids[0])
        canvas.services.selection.clear_note_selection()
        canvas.services.selection.clear_scene_selection()
        canvas.services.selection.set_items_selected([item], True, block_signals=False)
        canvas.services.selection.update_selection_outline()
        selection = RestorePastedSelectionCommand(set(), set(), list(command.item_ids))
        history.push(CompositeCommand([command, selection]))
    if edit.refused:
        return None
    canvas.services.tool_mode_controller.set_tool("select")
    canvas.ensureVisible(item)
    return item


def insert_image_for_window(window: MainWindowLike) -> None:
    path, _filter = QFileDialog.getOpenFileName(
        window, "Insert Image", "", "PNG or JPEG images (*.png *.jpg *.jpeg)"
    )
    if not path:
        return
    try:
        with wait_cursor(), Path(path).open("rb") as source:
            data = source.read(MAX_IMAGE_BYTES + 1)
        insert_image_bytes(active_canvas_for_window(window), data)
    except OSError as error:
        QMessageBox.warning(window, "Insert Image", open_error_message(error, path))
    except ValueError as error:
        QMessageBox.warning(window, "Insert Image", str(error))


def update_image_properties(canvas, item: ImageItem, state: dict) -> bool:
    validate_image_state(state)
    before = item.image_state()
    if before == state:
        return False
    history = canvas.services.history_service
    with guarded_native_edit(canvas, "image", history_service=history) as edit:
        command = UpdateSceneItemCommand(require_scene_record_id(item), before, state)
        command.redo(history.operations)
        history.push(command)
    return not edit.refused


class ImagePropertiesDialog(QDialog):
    def __init__(self, state: dict, parent=None) -> None:
        super().__init__(parent)
        spec = IMAGE_PROPERTIES_SPEC
        self.setWindowTitle(spec["title"])
        self._state = dict(state)
        self._dimensions = {key: state[key] for key in ("width", "height")}
        column = dialog_column(self)
        column.addWidget(
            secondary_label(
                spec["original"].format(
                    width=state["pixel_width"], height=state["pixel_height"]
                ),
                self,
            )
        )
        layout = form_rows()
        column.addLayout(layout)
        self.fields: dict[str, QDoubleSpinBox] = {}
        self._initial_values: dict[str, float] = {}
        for key, label in spec["fields"]:
            spin = TrimmedDoubleSpinBox(self)
            spin.setDecimals(spec["decimals"])
            spin.setRange(
                spec["size_minimum"]
                if key in {"width", "height"}
                else spec["coordinate_minimum"],
                spec["maximum"],
            )
            if key in self._dimensions:
                # Apply both limits to a completed number, not to each keystroke.
                spin.setKeyboardTracking(False)
            spin.setValue(state[key])
            self.fields[key] = spin
            self._initial_values[key] = spin.value()
            layout.addRow(label, spin)
        self.lock_aspect = QCheckBox(spec["lock_aspect"], self)
        self.lock_aspect.setChecked(state["lock_aspect"])
        align_checkbox(self.lock_aspect)
        layout.addRow(self.lock_aspect)
        self.fields["width"].valueChanged.connect(
            lambda _value: self._sync_size("width")
        )
        self.fields["height"].valueChanged.connect(
            lambda _value: self._sync_size("height")
        )
        self.lock_aspect.toggled.connect(
            lambda checked: self._sync_size("width", relock=True) if checked else None
        )
        self.opacity = TrimmedDoubleSpinBox(self)
        self.opacity.setRange(0, 100)
        self.opacity.setDecimals(spec["opacity_decimals"])
        self.opacity.setSuffix(spec["opacity_suffix"])
        self.opacity.setValue(state["opacity"] * 100)
        self._initial_values["opacity"] = self.opacity.value()
        layout.addRow(spec["opacity"], self.opacity)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column.addWidget(buttons)
        focus_for_typing(self.fields["x"])

    def _sync_size(self, changed: str, *, relock: bool = False) -> None:
        field = self.fields[changed]
        if not relock:
            self._dimensions[changed] = (
                self._state[changed]
                if field.value() == self._initial_values[changed]
                else field.value()
            )
        if not self.lock_aspect.isChecked():
            return
        other = "height" if changed == "width" else "width"
        peer = self.fields[other]
        # Keep full precision in the document. The two spin boxes round
        # independently, so their displayed ratio is only approximate.
        ratio = self._state["pixel_" + other] / self._state["pixel_" + changed]
        value = self._dimensions[changed]
        paired = value * ratio
        if value == self._state[changed] and math.isclose(
            paired, self._state[other], rel_tol=1e-14
        ):
            paired = self._state[other]
        elif not peer.minimum() <= paired <= peer.maximum():
            paired = min(max(paired, peer.minimum()), peer.maximum())
            value = paired / ratio
        self._dimensions.update({changed: value, other: paired})
        with QSignalBlocker(field), QSignalBlocker(peer):
            field.setValue(value)
            peer.setValue(paired)

    def image_state(self) -> dict:
        state = dict(self._state)
        state.update(self._dimensions)
        for key in ("x", "y"):
            spin = self.fields[key]
            # Opening and accepting the dialog is an exact no-op despite display rounding.
            if spin.value() != self._initial_values[key]:
                state[key] = spin.value()
        state["lock_aspect"] = self.lock_aspect.isChecked()
        if self.opacity.value() != self._initial_values["opacity"]:
            state["opacity"] = self.opacity.value() / 100
        return state


def selected_images_for(canvas) -> list[ImageItem]:
    return [
        item
        for item in document_item_lists_for(canvas)["images"]
        if item is not None and item.isSelected()
    ]


def has_selected_image(canvas) -> bool:
    return bool(selected_images_for(canvas))


def image_properties_for_window(window: MainWindowLike) -> None:
    canvas = active_canvas_for_window(window)
    items = selected_images_for(canvas)
    if not items:
        QMessageBox.information(
            window,
            IMAGE_PROPERTIES_SPEC["title"],
            IMAGE_PROPERTIES_SPEC["none_selected"],
        )
        return
    item = items[0]
    if len(items) > 1:
        choices = []
        for index, candidate in enumerate(items, start=1):
            state = candidate.image_state()
            choices.append(
                IMAGE_PROPERTIES_SPEC["choice"].format(
                    index=index,
                    width=state["pixel_width"],
                    height=state["pixel_height"],
                    x=state["x"],
                    y=state["y"],
                )
            )
        choice, accepted = QInputDialog.getItem(
            window,
            IMAGE_PROPERTIES_SPEC["title"],
            IMAGE_PROPERTIES_SPEC["choose"],
            choices,
            0,
            False,
        )
        if not accepted:
            return
        item = items[choices.index(choice)]
    dialog = ImagePropertiesDialog(item.image_state(), window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    before = item.sceneBoundingRect()
    try:
        if not update_image_properties(canvas, item, dialog.image_state()):
            return
    except ValueError as error:
        QMessageBox.warning(window, IMAGE_PROPERTIES_SPEC["title"], str(error))
        return
    # Follow the edited panel even if its group still spans the viewport.
    # Leave the view alone while part of a large image remains visible.
    bounds = item.sceneBoundingRect()
    viewport = canvas.viewport()
    if bounds != before and viewport is not None:
        visible = canvas.mapToScene(viewport.rect()).boundingRect()
        if not visible.intersects(bounds):
            canvas.ensureVisible(item)

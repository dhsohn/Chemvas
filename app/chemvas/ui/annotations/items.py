"""Shared annotation items owned by the Qt rendering boundary."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast, override

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QInputMethodEvent,
    QKeySequence,
    QPainter,
    QPen,
    QPolygonF,
    QTextBlockFormat,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsItemGroup,
    QGraphicsPathItem,
    QGraphicsRectItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

from chemvas.domain.document import (
    AnnotationCollection,
    image_bytes_from_state,
)
from chemvas.domain.document.images import Image, image_from_state, image_to_state
from chemvas.domain.document.notes import Note, note_to_state
from chemvas.domain.document.orbitals import orbital_from_state, orbital_to_state
from chemvas.domain.document.ring_fills import RingFill, ring_fill_to_state
from chemvas.features.annotations import sanitize_note_html
from chemvas.ui.annotations.formula_script import (
    insert_formula_text,
    reset_formula_typing,
)
from chemvas.ui.annotations.text import refresh_note_box_geometry
from chemvas.ui.canvas.graphics_items import (
    RING_FILL_Z_VALUE,
    ExportTextItem,
    NoSelectPolygonItem,
)
from chemvas.ui.scene.scene_record_ids import (
    bind_scene_record,
    new_scene_record_id,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from chemvas.domain.document import MoleculeModel
    from chemvas.domain.document.orbitals import Orbital


class RingFillItem(NoSelectPolygonItem):
    def __init__(
        self,
        document: AnnotationCollection[RingFill],
        model_provider: Callable[[], MoleculeModel],
        record_id: int,
    ) -> None:
        super().__init__()
        self.document = document
        self.model_provider = model_provider
        self.record_id = record_id
        bind_scene_record(self, document, record_id)
        self.setData(0, "ring")
        self.setData(3, record_id)
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setZValue(RING_FILL_Z_VALUE)
        self.render_geometry()
        self._render_fill()

    @override
    def data(self, key: int) -> Any:
        # Selection's topology role is a projection of the record, never a
        # second mutable list stored in QVariant data.
        if key == 2:
            return list(self.document.records[self.record_id].atom_ids)
        return super().data(key)

    def ring_state(self) -> dict[str, object]:
        return ring_fill_to_state(
            self.document.records[self.record_id], self.model_provider().atoms
        )

    def apply_ring_state(self, state: Mapping[str, object]) -> None:
        current = self.document.records[self.record_id]
        color = state.get("color", current.color)
        alpha = state.get("alpha", current.alpha)
        self.document.records[self.record_id] = RingFill(
            current.atom_ids,
            QColor(str(color)).name() if color else None,
            float(cast("float", alpha)) if color else 0.0,
        )
        self.render_geometry()
        self._render_fill()

    def set_fill(self, fill: QColor) -> None:
        self.apply_ring_state({"color": fill.name(), "alpha": fill.alphaF()})

    def render_geometry(self) -> None:
        points = self.ring_state()["points"]
        self.setPolygon(QPolygonF([QPointF(*point) for point in cast("list", points)]))

    def _render_fill(self) -> None:
        record = self.document.records[self.record_id]
        if record.color is None:
            self.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        else:
            color = QColor(record.color)
            color.setAlphaF(record.alpha)
            self.setBrush(QBrush(color))


class NoteItem(ExportTextItem):
    """Native editor projecting a document record.

    Text input, including Qt's native Undo, publishes its resulting value to the
    record. Reading or saving the document never interrogates this editor.
    """

    def __init__(
        self,
        notes: AnnotationCollection[Note],
        on_focus_out: Callable[[NoteItem], None] | None = None,
    ) -> None:
        super().__init__()
        self.notes = notes
        self.record_id = new_scene_record_id()
        notes.records[self.record_id] = Note()
        bind_scene_record(self, notes, self.record_id)
        self.setData(0, "note")
        self.setData(3, self.record_id)
        self._on_focus_out = on_focus_out
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsFocusable, True)
        self._last_text = ""
        self._last_html = ""
        self.format_popup_open = False
        self._fitting_text_width = False
        self._derived_layout: Callable[[NoteItem], None] | None = None
        document = self.document()
        assert document is not None
        document.contentsChanged.connect(self._text_changed)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.publish_text()

    def note_state(self) -> dict[str, object]:
        return note_to_state(self.notes.records[self.record_id])

    def begin_draft(self) -> None:
        self.notes.records[self.record_id] = replace(
            self.notes.records[self.record_id], draft=True
        )

    @property
    def empty_draft(self) -> bool:
        record = self.notes.records.get(self.record_id)
        return record is not None and record.empty_draft

    @property
    def committed_blank(self) -> bool:
        # Restored blank records have a formatted baseline. A new editor can
        # have the same styling, but remains a draft until its first commit.
        record = self.notes.records.get(self.record_id)
        return (
            not self._last_text.strip()
            and bool(self._last_html)
            and record is not None
            and not record.draft
        )

    def set_native_caption(self, placement: tuple[float, float, str, float]) -> None:
        from chemvas.ui.canvas.native_document_layout import place_native_caption

        self.notes.records[self.record_id] = replace(
            self.notes.records[self.record_id], native_caption=placement
        )
        place_native_caption(self, placement)
        self.publish_text()

    def publish_text(self) -> None:
        # Document reset can dispose an editor after its record has gone.
        current = self.notes.records.get(self.record_id)
        if current is not None:
            text = self.toPlainText()
            draft = current.draft
            if self._last_text.strip() and self.hasFocus():
                # Clearing an existing note deletes it on blur. Stage that
                # deletion now while keeping the live editor for text Undo.
                draft = not text.strip()
            updated = replace(
                current,
                text=text,
                html=sanitize_note_html(self.toHtml()) or "",
                draft=draft,
            )
            if updated != current:
                self.notes.records[self.record_id] = updated

    def set_derived_layout(self, layout: Callable[[NoteItem], None] | None) -> None:
        """Install the placement recomputed from the text after each change.

        Native captions anchor their source justification point by measuring
        the laid-out text, so any change of content or format must re-measure
        it before the selection box and scene bounds read the item.
        """
        self._derived_layout = layout
        self.refresh_derived_layout()

    def refresh_derived_layout(self) -> None:
        if self._derived_layout is not None:
            self._derived_layout(self)
        refresh_note_box_geometry(self)

    def _text_changed(self) -> None:
        self._fit_text_width()
        self.refresh_derived_layout()
        self.publish_text()

    @override
    def setHtml(self, html: str | None) -> None:
        super().setHtml(html)
        # Rollback deliberately blocks QTextDocument signals. Explicit text
        # replacement still has to restore the document record and its derived
        # layout in that case.
        self._fit_text_width()
        self.refresh_derived_layout()
        self.publish_text()

    @override
    def setPlainText(self, text: str | None) -> None:
        super().setPlainText(text)
        self._fit_text_width()
        self.refresh_derived_layout()
        self.publish_text()

    @override
    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:
        current = self.notes.records.get(self.record_id)
        if current is not None:
            if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
                if (current.x, current.y) != (value.x(), value.y()):
                    self.notes.records[self.record_id] = replace(
                        current, x=value.x(), y=value.y()
                    )
            elif change == QGraphicsItem.GraphicsItemChange.ItemRotationHasChanged:
                if current.rotation != float(value):
                    self.notes.records[self.record_id] = replace(
                        current, rotation=float(value)
                    )
        return super().itemChange(change, value)

    def _fit_text_width(self) -> None:
        """Give paragraphs the longest natural line's width, without wrapping."""
        if self._fitting_text_width:
            return
        self._fitting_text_width = True
        try:
            self.setTextWidth(-1)
            document = self.document()
            if document is not None:
                self.setTextWidth(document.idealWidth())
        finally:
            self._fitting_text_width = False

    @override
    def sceneEvent(self, event) -> bool:
        if (
            event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
            and event.modifiers() == Qt.KeyboardModifier.ShiftModifier
            and self.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
        ):
            # Backtab has no note-editing command. Do not let Qt move focus
            # into the window's toolbar/status-bar tab chain instead.
            event.accept()
            return True
        return super().sceneEvent(event)

    def _keep_line_height(self, insert: Callable[[], None]) -> None:
        document = self.document()
        assert document is not None
        current = self.textCursor().blockFormat()
        spacing = QTextBlockFormat()
        spacing.setLineHeight(current.lineHeight(), current.lineHeightType())
        changes: list[tuple[int, int]] = []

        def record(position: int, _removed: int, added: int) -> None:
            changes.append((position, position + added))

        document.contentsChange.connect(record)
        try:
            insert()
        finally:
            document.contentsChange.disconnect(record)
        if not changes:
            return
        caret = QTextCursor(self.textCursor())
        wanted = (current.lineHeight(), current.lineHeightType())
        block = document.findBlock(min(start for start, _ in changes))
        end = document.findBlock(
            min(max(stop for _, stop in changes), document.characterCount() - 1)
        )
        # Each block-format command becomes Qt's redo caret target at that
        # paragraph's end, so only touch paragraphs that lost the spacing.
        edit: QTextCursor | None = None
        try:
            while block.isValid() and block.position() <= end.position():
                fmt = block.blockFormat()
                if (fmt.lineHeight(), fmt.lineHeightType()) != wanted:
                    if edit is None:
                        edit = QTextCursor(document)
                        edit.joinPreviousEditBlock()
                    edit.setPosition(block.position())
                    edit.mergeBlockFormat(spacing)
                block = block.next()
            if edit is not None:
                # Qt still leaves redo on the last formatting op when several
                # blocks change; a no-op insert/delete in the same undo group
                # re-anchors the caret after the pasted text without altering it.
                edit.setPosition(caret.position())
                edit.insertText(" ")
                edit.deletePreviousChar()
        finally:
            if edit is not None:
                edit.endEditBlock()
        self.setTextCursor(caret)

    @override
    def keyPressEvent(self, event) -> None:
        cursor = self.textCursor()
        if (
            event.matches(QKeySequence.StandardKey.Paste)
            and self.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
        ):
            clipboard = QApplication.clipboard()
            mime = clipboard.mimeData() if clipboard is not None else None

            def paste() -> None:
                if mime is not None and not mime.hasHtml():
                    if insert_formula_text(cursor, mime):
                        self.setTextCursor(cursor)
                        event.accept()
                        return
                    if reset_formula_typing(cursor, mime):
                        self.setTextCursor(cursor)
                super(NoteItem, self).keyPressEvent(event)

            self._keep_line_height(paste)
            return
        if (
            event is not None
            and self.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
            and insert_formula_text(cursor, event)
        ):
            self.setTextCursor(cursor)
            event.accept()
            return
        if reset_formula_typing(cursor, event):
            self.setTextCursor(cursor)
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            and self.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
            and not cursor.hasSelection()
            and not cursor.block().text()
            and cursor.currentList() is None
        ):
            # Qt resets a formatted empty block on Return. Notes deliberately
            # apply line spacing, so preserve it and insert the requested block.
            cursor.insertBlock(cursor.blockFormat(), cursor.charFormat())
            self.setTextCursor(cursor)
            event.accept()
            return
        super().keyPressEvent(event)

    @override
    def inputMethodEvent(self, event: QInputMethodEvent | None) -> None:
        cursor = self.textCursor()
        if (
            event is not None
            and self.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
            and insert_formula_text(cursor, event)
        ):
            self.setTextCursor(cursor)
            event.accept()
            return
        if reset_formula_typing(cursor, event):
            self.setTextCursor(cursor)
        super().inputMethodEvent(event)

    @override
    def dropEvent(self, event) -> None:
        if self.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable:

            def drop() -> None:
                super(NoteItem, self).dropEvent(event)

            self._keep_line_height(drop)
        else:
            super().dropEvent(event)

    def committed_text(self) -> str:
        return self._last_text

    def set_committed_text(self, text: str) -> None:
        self._last_text = str(text)
        record = self.notes.records.get(self.record_id)
        if record is not None and record.draft and self._last_text:
            self.notes.records[self.record_id] = replace(record, draft=False)

    def committed_html(self) -> str:
        return self._last_html

    def set_committed_html(self, html: str) -> None:
        self._last_html = str(html)

    def _canvas_owns_modal_dialog(self) -> bool:
        dialog = QApplication.activeModalWidget()
        parent = dialog.parentWidget() if dialog is not None else None
        scene = self.scene()
        if parent is None or scene is None:
            return False
        return any(view.window() is parent.window() for view in scene.views())

    @override
    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if event.reason() == Qt.FocusReason.PopupFocusReason or (
            event.reason() == Qt.FocusReason.ActiveWindowFocusReason
            and (self.format_popup_open or self._canvas_owns_modal_dialog())
        ):
            # A dialog for this drawing borrows focus. Switching to another
            # drawing still commits the edit. Native pickers may have no Qt widget.
            return
        if self._on_focus_out is not None:
            self._on_focus_out(self)


_SOURCE_KEYS = ("mime_type", "data_base64", "pixel_width", "pixel_height")


class ImageItem(QGraphicsRectItem):
    """Retain encoded original bytes; painting always includes the whole raster.

    The inherited rect, position, opacity and data roles are captured by the
    existing exact transaction savepoint. The decoded pixels never mutate.
    """

    def __init__(
        self, state: Mapping[str, object], document: AnnotationCollection[Image]
    ) -> None:
        super().__init__()
        data = image_bytes_from_state(state)
        image = QImage.fromData(
            data, "PNG" if state["mime_type"] == "image/png" else "JPEG"
        )
        if image.isNull() or (image.width(), image.height()) != (
            state["pixel_width"],
            state["pixel_height"],
        ):
            raise ValueError(
                "The embedded image could not be decoded at its original dimensions."
            )
        if image.textKeys():
            # The document keeps the encoded source, but a rendered figure must
            # not inherit its comments/authorship text through QSvgGenerator.
            # Construct from pixels: setText(key, "") retains the text keys.
            pixels = image.constBits()
            assert pixels is not None
            # SIP accepts a const pixel pointer; the stubs list only bytes.
            rendered = QImage(  # type: ignore[call-overload]
                pixels,
                image.width(),
                image.height(),
                image.bytesPerLine(),
                image.format(),
            ).copy()
            if rendered.isNull():
                raise ValueError(
                    "The embedded image pixels could not be copied for rendering."
                )
            if image.colorTable():
                rendered.setColorTable(image.colorTable())
            rendered.setColorSpace(image.colorSpace())
            image = rendered
        image.setDevicePixelRatio(1.0)
        self._image = image
        self.document = document
        self.record_id = new_scene_record_id()
        document.records[self.record_id] = image_from_state(state)
        bind_scene_record(self, document, self.record_id)
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setData(0, "image")
        self.setData(3, self.record_id)
        self.setFlag(self.GraphicsItemFlag.ItemIsSelectable, True)
        # image_bytes_from_state already validated this exact constructor input.
        self._render_geometry()

    def image(self) -> QImage:
        return QImage(self._image)

    def export_scene_bounding_rect(self) -> QRectF:
        if self.effectiveOpacity() <= 0.0:
            return QRectF()
        return self.sceneBoundingRect()

    def image_state(self) -> dict[str, object]:
        return image_to_state(self.document.records[self.record_id])

    def apply_image_state(self, state: Mapping[str, object]) -> None:
        # The constructor authenticated these immutable bytes. Validate all
        # fields again, but do not decode the same raster on every pointer frame.
        record = image_from_state(state)
        source = self.image_state()
        if any(state[key] != source[key] for key in _SOURCE_KEYS):
            raise ValueError(
                "An image source cannot be replaced; insert a new image instead."
            )
        self.document.records[self.record_id] = record
        self._render_geometry()

    def _render_geometry(self) -> None:
        record = self.document.records[self.record_id]
        self.setRect(0.0, 0.0, record.width, record.height)
        self.setPos(record.x, record.y)
        self.setOpacity(record.opacity)
        self.setZValue(record.z)

    @override
    def paint(
        self,
        painter: QPainter | None,
        option: QStyleOptionGraphicsItem | None,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        if painter is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(self.rect(), self._image, QRectF(self._image.rect()))
        painter.restore()


class OrbitalItem(QGraphicsItemGroup):
    def __init__(
        self,
        state: Mapping[str, object],
        document: AnnotationCollection[Orbital],
        lobes: list[QGraphicsItem],
        base_handle_dist: float,
    ) -> None:
        super().__init__()
        # The children paint the orbital. Qt's group would add a selection
        # rectangle even in figure exports, outside our selection overlays.
        self.setFlag(self.GraphicsItemFlag.ItemHasNoContents, True)
        for lobe in lobes:
            self.addToGroup(lobe)
        record = orbital_from_state(state)
        self.document = document
        self.record_id = new_scene_record_id()
        document.records[self.record_id] = record
        bind_scene_record(self, document, self.record_id)
        self.setData(0, "orbital")
        self.setData(3, self.record_id)
        self.base_handle_dist = base_handle_dist
        self._lobe_center = QPointF(*record.center)
        self._render_geometry()

    def refresh_lobes(
        self,
        build_orbital_items: Callable[[QPointF, str], list[QGraphicsItem]],
        base_handle_dist: float,
    ) -> None:
        record = self.document.records[self.record_id]
        lobes = build_orbital_items(self._lobe_center, record.kind)
        scene = self.scene()
        for child in self.childItems():
            self.removeFromGroup(child)
            if scene is not None:
                scene.removeItem(child)
        self.setPos(0, 0)
        self.setScale(1)
        self.setRotation(0)
        for lobe in lobes:
            self.addToGroup(lobe)
        self.base_handle_dist = base_handle_dist
        self._render_geometry()

    def orbital_state(self) -> dict[str, object]:
        return orbital_to_state(self.document.records[self.record_id])

    def export_scene_bounding_rect(self) -> QRectF:
        # Rotating the group's enclosing rectangle would include empty corners.
        bounds = QRectF()
        for child in self.childItems():
            bounds = bounds.united(self.lobe_export_bounds(child))
        return bounds

    def lobe_export_bounds(self, child: QGraphicsItem) -> QRectF:
        if not child.isVisible() or child.effectiveOpacity() == 0:
            return QRectF()
        if isinstance(child, QGraphicsPathItem):
            # The round pen extends equally in every direction. Measuring the
            # curve first avoids Qt's coarser stroked hit path at large scales.
            rect = child.mapToScene(child.path()).boundingRect()
            radius = abs(self.scale()) * child.pen().widthF() / 2
            return rect.adjusted(-radius, -radius, radius, radius)
        # The antibonding orbital also has a nodal line with round caps.
        return child.mapToScene(child.shape()).boundingRect()

    def apply_orbital_state(self, state: Mapping[str, object]) -> None:
        record = orbital_from_state({**self.orbital_state(), **state})
        if record.kind != self.document.records[self.record_id].kind:
            raise ValueError("An orbital kind cannot be replaced in place.")
        self.document.records[self.record_id] = record
        self._render_geometry()

    def _render_geometry(self) -> None:
        record = self.document.records[self.record_id]
        center = QPointF(*record.center)
        self.setPos(center - self._lobe_center)
        self.setTransformOriginPoint(self._lobe_center)
        self.setScale(record.scale)
        self.setRotation(record.rotation)
        # Handle drawing uses the same rendered center and scale metric.
        self.setData(1, {"center": center, "base_handle_dist": self.base_handle_dist})
        self.setData(2, {"kind": record.kind})


__all__ = ["ImageItem", "NoteItem", "OrbitalItem", "RingFillItem"]

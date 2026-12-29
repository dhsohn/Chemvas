from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import TYPE_CHECKING

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QTransform
from PyQt6.QtWidgets import QGraphicsView

from chemvas.domain.transactions import add_recovery_error_note
from chemvas.ui.transactions.scene_rect import (
    SceneRectStateSnapshot,
    ViewSceneRectStateSnapshot,
    set_explicit_scene_rect,
    set_explicit_view_scene_rect,
)
from chemvas.ui.window.main_window_config import (
    FIT_VIEW_MARGIN,
    ZOOM_MAX,
    ZOOM_MIN,
    ZOOM_STEP,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_MISSING_CAPTURE_ATTRIBUTE = object()


def _capture_optional_attribute(target: object, name: str) -> object:
    return getattr(target, name, _MISSING_CAPTURE_ATTRIBUTE)


@dataclass(slots=True, kw_only=True)
class CanvasSceneRectStateSnapshot:
    canvas: object
    scene: object | None
    scene_state: SceneRectStateSnapshot | None
    view_state: ViewSceneRectStateSnapshot | None
    active: bool = True
    recovery_errors: list[BaseException] = field(default_factory=list)

    @classmethod
    def capture(cls, canvas) -> CanvasSceneRectStateSnapshot:
        scene_getter = _capture_optional_attribute(canvas, "scene")
        scene = scene_getter() if callable(scene_getter) else None
        scene_state = None
        scene_rect = _capture_optional_attribute(scene, "sceneRect")
        set_scene_rect = _capture_optional_attribute(scene, "setSceneRect")
        if scene is not None and callable(scene_rect) and callable(set_scene_rect):
            scene_state = SceneRectStateSnapshot.capture(
                scene,
                scene_rect_getter=scene_rect,
                set_scene_rect_setter=set_scene_rect,
            )
        view_state = None
        view_scene_rect = _capture_optional_attribute(canvas, "sceneRect")
        view_set_scene_rect = _capture_optional_attribute(canvas, "setSceneRect")
        if callable(view_scene_rect) and callable(view_set_scene_rect):
            view_state = ViewSceneRectStateSnapshot.capture(
                canvas,
                scene_rect_getter=view_scene_rect,
                set_scene_rect_setter=view_set_scene_rect,
            )
        return cls(
            canvas=canvas,
            scene=scene,
            scene_state=scene_state,
            view_state=view_state,
        )

    @staticmethod
    def _restore_once(snapshot) -> tuple[BaseException, ...]:
        recovery_errors = getattr(snapshot, "recovery_errors", None)
        prior_count = len(recovery_errors) if isinstance(recovery_errors, list) else 0
        try:
            snapshot.restore()
        except Exception as error:
            return (error,)
        if isinstance(recovery_errors, list):
            return tuple(recovery_errors[prior_count:])
        return ()

    def restore(self) -> None:
        if not self.active:
            return
        errors: list[BaseException] = []
        # An inherited view reports its scene's live rect, so restore the scene
        # first and then verify the view's inherited/explicit value.
        for snapshot in (self.scene_state, self.view_state):
            if snapshot is None:
                continue
            attempt_errors = self._restore_once(snapshot)
            if snapshot.active:
                errors.extend(attempt_errors)
            else:
                self.recovery_errors.extend(attempt_errors)
        if errors:
            raise BaseExceptionGroup(
                "scene/view rect rollback failed",
                [*self.recovery_errors, *errors],
            )
        self.active = False

    def release(self) -> None:
        if self.view_state is not None:
            self.view_state.release()
        if self.scene_state is not None:
            self.scene_state.release()
        self.active = False


def shortcut_modifiers_for(event) -> Qt.KeyboardModifier:
    mask = (
        Qt.KeyboardModifier.ShiftModifier
        | Qt.KeyboardModifier.ControlModifier
        | Qt.KeyboardModifier.AltModifier
    )
    return event.modifiers() & mask


def chemdraw_shortcut_text_for(event) -> str:
    """Use Shift, not Caps Lock text casing, for ASCII letter variants."""
    text = event.text()
    if len(text) == 1 and ("a" <= text <= "z" or "A" <= text <= "Z"):
        return (
            text.upper()
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            else text.lower()
        )
    # Preserve keyboard-layout punctuation/digits and non-ASCII/IME text.
    return text


def reset_view_transform_for(canvas) -> None:
    state = canvas.runtime_state.input_view_state
    state.base_transform = QTransform()
    state.perspective_shear = 0.0
    state.perspective_scale_y = 1.0
    # Keep the current magnification: scrolling and gestures clear the
    # transient rotation/perspective but must not snap zoom back to 100%.
    update_view_transform_for(canvas)


def update_view_transform_for(canvas) -> None:
    state = canvas.runtime_state.input_view_state
    transform = QTransform(state.base_transform)
    if state.zoom != 1.0:
        transform.scale(state.zoom, state.zoom)
    if state.perspective_shear or state.perspective_scale_y != 1.0:
        transform.shear(state.perspective_shear, 0.0)
        transform.scale(1.0, state.perspective_scale_y)
    canvas.setTransform(transform)


def viewport_center_scene_pos_for(canvas):
    return canvas.mapToScene(canvas.viewport().rect().center())


def focused_scene_item_for(canvas: object) -> object | None:
    scene = getattr(canvas, "scene", None)
    if not callable(scene):
        return None
    return scene().focusItem()


def set_scene_rect_for(canvas, rect) -> None:
    snapshot = CanvasSceneRectStateSnapshot.capture(canvas)
    try:
        if snapshot.scene is not None and snapshot.scene_state is not None:
            set_explicit_scene_rect(
                snapshot.scene,
                rect,
                scene_rect_getter=snapshot.scene_state.scene_rect_getter,
                set_scene_rect_setter=snapshot.scene_state.set_scene_rect_setter,
            )
        if snapshot.view_state is not None:
            set_explicit_view_scene_rect(
                canvas,
                rect,
                scene_rect_getter=snapshot.view_state.scene_rect_getter,
                set_scene_rect_setter=snapshot.view_state.set_scene_rect_setter,
            )
        snapshot.release()
    except Exception as original_error:
        try:
            snapshot.restore()
        except Exception as rollback_error:
            add_recovery_error_note(
                original_error,
                rollback_error,
                phase="restoring the scene and view rects",
            )
        else:
            for recovered_error in snapshot.recovery_errors:
                add_recovery_error_note(
                    original_error,
                    recovered_error,
                    phase="restoring the scene and view rects",
                )
        raise


def set_focused_scene_item_for(canvas, item) -> None:
    scene = getattr(canvas, "scene", None)
    if callable(scene):
        scene().setFocusItem(item)


def scene_pos_from_global_pos_for(canvas, global_pos):
    viewport = canvas.viewport()
    viewport_pos = viewport.mapFromGlobal(global_pos)
    if not viewport.rect().contains(viewport_pos):
        return None
    return canvas.mapToScene(viewport_pos)


def scroll_view_by_for(canvas, dx: int, dy: int) -> bool:
    if not dx and not dy:
        return False
    if holds_whole_sheet_for(canvas):
        return True
    horizontal = canvas.horizontalScrollBar()
    vertical = canvas.verticalScrollBar()
    horizontal.setValue(horizontal.value() + dx)
    vertical.setValue(vertical.value() + dy)
    return True


def follow_history_for(canvas, replay: Callable[[], None]) -> None:
    """Follow a restored selection without panning to an unrelated one."""
    view = canvas
    if not isinstance(view, QGraphicsView) or not view.isVisible():
        replay()
        return
    before = canvas.services.selection.outline_service.current_selection_frame_rect()
    replay()
    reveal_selection_for(canvas, previous_frame=before)
    canvas.services.hover.refresh_after_geometry_change()


def reveal_selection_for(canvas, *, previous_frame: QRectF | None = None) -> None:
    """Pan just the axes needed to see a pasted, nudged or restored selection."""
    view = canvas
    if not isinstance(view, QGraphicsView) or not view.isVisible():
        return
    viewport = view.viewport()
    frame = canvas.services.selection.outline_service.current_selection_frame_rect()
    if viewport is None or frame is None or frame == previous_frame:
        return
    box = view.mapFromScene(frame).boundingRect()

    def offset(start: int, end: int, span: int) -> int:
        # Keep the visible end of a wide selection while nudging vertically
        # (and vice versa). If entirely outside, reveal the nearer end.
        size = end - start + 1
        if size > span:
            if start >= span:
                return start
            if end < 0:
                return end - span + 1
            return 0
        margin = min(24, (span - size) // 2)
        if start < 0:
            return start - margin
        if end >= span:
            return end - span + 1 + margin
        return 0

    scroll_view_by_for(
        canvas,
        offset(box.left(), box.right(), viewport.width()),
        offset(box.top(), box.bottom(), viewport.height()),
    )


def zoom_percent_for(canvas) -> int:
    return max(1, round(float(canvas.runtime_state.input_view_state.zoom) * 100))


def _notify_zoom_changed_for(canvas) -> None:
    callback = canvas.runtime_state.callback_state.zoom
    if callback is not None:
        callback(zoom_percent_for(canvas))


def holds_whole_sheet_for(canvas) -> bool:
    """Whether the fitted sheet is all there is to see, so nothing scrolls."""
    return canvas.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def sync_scroll_bars_for(canvas) -> None:
    """Show scroll bars unless the fitted view already holds everything.

    The scene keeps a margin around the sheet to pan into, which alone would
    put a scroll bar beside a page that is shown whole. Without the bars the
    sheet stays centered.
    """
    from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for
    from chemvas.ui.canvas.sheet_setup_logic import sheet_scene_bounds

    fitted = False
    if canvas.runtime_state.input_view_state.sheet_fit_limit is not None:
        sheet = sheet_rect_for(canvas)
        shown = canvas.mapFromScene(sheet).boundingRect().size()
        room = canvas.maximumViewportSize()
        fitted = (
            shown.width() <= room.width()
            and shown.height() <= room.height()
            and canvas.sceneRect()
            == QRectF(*sheet_scene_bounds(sheet.width(), sheet.height()))
        )
    policy = (
        Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        if fitted
        else Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    canvas.setHorizontalScrollBarPolicy(policy)
    canvas.setVerticalScrollBarPolicy(policy)
    if fitted:
        canvas.centerOn(sheet.center())


def set_zoom_for(
    canvas, factor: float, *, under_mouse: bool = False, position: QPointF | None = None
) -> float:
    state = canvas.runtime_state.input_view_state
    # Clamping alone would turn NaN into the maximum zoom.
    if not isfinite(factor):
        return float(state.zoom)
    bounded = max(ZOOM_MIN, min(ZOOM_MAX, float(factor)))
    # A step past a limit must not cancel Fit when the scale cannot change.
    if bounded == state.zoom and bounded != factor:
        return bounded
    factor = bounded
    if position is not None:
        # Qt's AnchorUnderMouse relies on the last mouse move, which may be
        # stale or absent for a trackpad gesture. Capture the event point
        # before changing either the transform or the scroll bar policies.
        target = canvas.viewportTransform().inverted()[0].map(position)
    state.zoom = factor
    state.sheet_fit_limit = None
    sync_scroll_bars_for(canvas)
    if position is not None:
        update_view_transform_for(canvas)
        viewport = canvas.viewport()
        center = QPointF(viewport.width() / 2, viewport.height() / 2)
        inverse = canvas.viewportTransform().inverted()[0]
        canvas.centerOn(target + (inverse.map(center) - inverse.map(position)))
    elif under_mouse:
        previous_anchor = canvas.transformationAnchor()
        canvas.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        update_view_transform_for(canvas)
        canvas.setTransformationAnchor(previous_anchor)
    else:
        # The view keeps AnchorViewCenter, so setTransform holds the viewport
        # centre point steady across the magnification change.
        update_view_transform_for(canvas)
    _notify_zoom_changed_for(canvas)
    return factor


def apply_pinch_for(canvas, event, *, on_viewport: bool) -> None:
    reset_view_transform_for(canvas)
    value = getattr(event, "value", None)
    delta = value() if callable(value) else 0.0
    if delta:
        position = event.position()
        if not on_viewport:
            position = canvas.viewport().mapFrom(canvas, position)
        zoom = canvas.runtime_state.input_view_state.zoom
        set_zoom_for(canvas, zoom * (1.0 + delta), position=position)
    event.accept()


def zoom_in_for(canvas, *, step: float = ZOOM_STEP, under_mouse: bool = False) -> float:
    return set_zoom_for(
        canvas,
        float(canvas.runtime_state.input_view_state.zoom) * step,
        under_mouse=under_mouse,
    )


def zoom_out_for(
    canvas, *, step: float = ZOOM_STEP, under_mouse: bool = False
) -> float:
    return set_zoom_for(
        canvas,
        float(canvas.runtime_state.input_view_state.zoom) / step,
        under_mouse=under_mouse,
    )


def reset_zoom_for(canvas) -> float:
    return set_zoom_for(canvas, 1.0)


def fit_canvas_to_view_for(
    canvas, *, margin: float = FIT_VIEW_MARGIN, max_zoom: float = ZOOM_MAX
) -> float:
    from chemvas.ui.canvas.sheet_setup_access import (
        refresh_canvas_scroll_range_for,
        sheet_rect_for,
    )

    if not refresh_canvas_scroll_range_for(canvas):
        return float(canvas.runtime_state.input_view_state.zoom)
    sheet = sheet_rect_for(canvas)
    # The size without scroll bars, so showing one cannot change the answer.
    viewport = canvas.maximumViewportSize()
    if (
        sheet.width() <= 0
        or sheet.height() <= 0
        or viewport.width() <= 0
        or viewport.height() <= 0
    ):
        return float(canvas.runtime_state.input_view_state.zoom)
    factor = (
        min(viewport.width() / sheet.width(), viewport.height() / sheet.height())
        * margin
    )
    set_zoom_for(canvas, min(factor, max_zoom))
    state = canvas.runtime_state.input_view_state
    state.sheet_fit_limit = max_zoom
    state.sheet_fit_basis = (viewport, sheet)
    sync_scroll_bars_for(canvas)
    canvas.centerOn(sheet.center())
    return float(canvas.runtime_state.input_view_state.zoom)


def show_whole_sheet_for(canvas) -> None:
    """Bring a newly opened document's sheet into view, never above 100%."""
    fit_canvas_to_view_for(canvas, max_zoom=1.0)


def keep_sheet_fitted_for(canvas) -> None:
    """Fit again after the view or sheet changed size, unless the user zoomed."""
    from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for

    state = canvas.runtime_state.input_view_state
    if state.sheet_fit_limit is not None and state.sheet_fit_basis != (
        canvas.maximumViewportSize(),
        sheet_rect_for(canvas),
    ):
        fit_canvas_to_view_for(canvas, max_zoom=state.sheet_fit_limit)


def should_override_chemdraw_shortcut_for(canvas, event) -> bool:
    hover = canvas.runtime_state.hover_preview_state
    return structure_edit_shortcut_matches(
        event, atom=hover.atom_id is not None, bond=hover.bond_id is not None
    )


def structure_edit_shortcut_matches(event, *, atom: bool, bond: bool) -> bool:
    modifiers = shortcut_modifiers_for(event)
    if modifiers not in (
        Qt.KeyboardModifier.NoModifier,
        Qt.KeyboardModifier.ShiftModifier,
    ):
        return False
    # The shared mask leaves out Meta, the Mac's Control key.
    if event.modifiers() & Qt.KeyboardModifier.MetaModifier:
        return False
    text = chemdraw_shortcut_text_for(event)
    if atom:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return True
        return text in {
            "+",
            "-",
            "0",
            "1",
            "2",
            "3",
            "4",
            "5",
            "6",
            "7",
            "8",
            "9",
            "a",
            "b",
            "c",
            "d",
            "e",
            "f",
            "h",
            "i",
            "k",
            "l",
            "m",
            "n",
            "o",
            "p",
            "q",
            "r",
            "s",
            "u",
            "v",
            "w",
            "x",
            "z",
            "A",
            "B",
            "C",
            "E",
            "F",
            "H",
            "K",
            "L",
            "M",
            "N",
            "O",
            "P",
            "Q",
            "S",
            "Y",
            "Z",
        }
    if bond:
        return text in {
            "1",
            "2",
            "3",
            "4",
            "5",
            "6",
            "7",
            "8",
            "9",
            "0",
            "a",
            "b",
            "c",
            "d",
            "h",
            "l",
            "r",
            "w",
            "B",
            "D",
            "H",
        }
    return False


__all__ = [
    "CanvasSceneRectStateSnapshot",
    "apply_pinch_for",
    "chemdraw_shortcut_text_for",
    "fit_canvas_to_view_for",
    "focused_scene_item_for",
    "follow_history_for",
    "holds_whole_sheet_for",
    "keep_sheet_fitted_for",
    "reset_view_transform_for",
    "reset_zoom_for",
    "reveal_selection_for",
    "scene_pos_from_global_pos_for",
    "scroll_view_by_for",
    "set_focused_scene_item_for",
    "set_scene_rect_for",
    "set_zoom_for",
    "shortcut_modifiers_for",
    "should_override_chemdraw_shortcut_for",
    "show_whole_sheet_for",
    "structure_edit_shortcut_matches",
    "sync_scroll_bars_for",
    "update_view_transform_for",
    "viewport_center_scene_pos_for",
    "zoom_in_for",
    "zoom_out_for",
    "zoom_percent_for",
]

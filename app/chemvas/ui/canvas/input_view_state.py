from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PyQt6.QtGui import QTransform

if TYPE_CHECKING:
    from PyQt6.QtCore import QRectF, QSize


@dataclass(slots=True)
class InputViewState:
    base_transform: QTransform = field(default_factory=QTransform)
    perspective_shear: float = 0.0
    perspective_scale_y: float = 1.0
    # Persistent view magnification (1.0 == 100%). Survives the transform
    # resets that scrolling and native gestures trigger, unlike the transient
    # rotation/perspective tracked above.
    zoom: float = 1.0
    # While set, the view keeps the whole sheet visible as it is resized, up to
    # this zoom. Any other zoom change clears it.
    sheet_fit_limit: float | None = None
    # The view size and sheet that the fitted zoom was worked out for.
    sheet_fit_basis: tuple[QSize, QRectF] | None = None
    start_hint_shown: bool = False


__all__ = ["InputViewState"]

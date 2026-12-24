from __future__ import annotations

# Light palette with a teal accent. Kept as a single source of truth so the
# whole app stays visually consistent; a future dark theme can swap these values.
# Neutrals stay warm-gray; the accent ramp carries every "active/primary" cue
# (selected tool, focus ring, primary button, selection highlight).
PALETTE = {
    "surface_app": "#f1f1f0",
    "surface_bar": "#fbfbfa",
    "surface_context": "#f4f4f3",
    "surface_panel": "#fbfbfa",
    "surface_canvas": "#ffffff",
    "surface_input": "#ffffff",
    # The desk around the page, a step darker than the bars.
    "surface_desk": "#e9e8e6",
    "sheet_border": "#d9d8d5",
    "surface_pop": "#ffffff",
    "border": "#e4e4e1",
    "border_soft": "#e0e0dd",
    "border_strong": "#cfcfca",
    "text": "#232322",
    "text_muted": "#6f6f6c",
    "text_faint": "#9b9b96",
    "icon": "#2f2f2c",
    "icon_muted": "#8c8c87",
    "hover": "#ededeb",
    "pressed": "#e2e2df",
    "scrollbar": "#c4c4be",
    "scrollbar_hover": "#a6a6a0",
    # Teal accent ramp.
    "accent": "#0d9488",
    "accent_hover": "#0f766e",
    "accent_pressed": "#115e59",
    "accent_contrast": "#ffffff",
    # Active/checked controls read as a soft teal, no longer flat gray.
    "checked_bg": "#d6ece7",
    "checked_border": "#5fb3a6",
    "checked_text": "#0b5750",
    # Item-view row selection: a solid accent row while the window is active and
    # a visibly tinted row (never the plain surface) once it loses focus.
    "selection_bg": "#0f766e",
    "selection_text": "#ffffff",
    "selection_inactive_bg": "#bfdcd6",
    "selection_inactive_text": "#0b5750",
    # Disabled form controls: a recessed fill with a soft border and faint text
    # so they never read as editable inputs or clickable buttons.
    "disabled_bg": "#ebebe8",
    "disabled_border": "#dcdcd8",
    "disabled_text": "#9b9b96",
    # Status semantics used by shell chrome and preview surfaces.
    "danger_bg": "#f6eded",
    "danger_border": "#dbbcbc",
    "danger_text": "#8a2020",
}


SHAPE_FILL_TINT = 0.12
RING_FILL_TINT = 0.25


def pastel_rgb(rgb: tuple[int, int, int], tint: float) -> tuple[int, int, int]:
    """Original opaque pastel blend used for shape panels and ring fills."""
    return (
        round(255 - (255 - rgb[0]) * tint),
        round(255 - (255 - rgb[1]) * tint),
        round(255 - (255 - rgb[2]) * tint),
    )


__all__ = ["PALETTE", "RING_FILL_TINT", "SHAPE_FILL_TINT", "pastel_rgb"]

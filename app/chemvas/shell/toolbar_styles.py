from __future__ import annotations

from chemvas.shell.palette import PALETTE

_P = PALETTE

# The two bars share one scale: a 20 px glyph in a 32 px button on the tool
# bar, an 18 px glyph in a 26 px button on the context bar, 4 px between
# buttons and 12 px between groups.
TOOLBAR_THICKNESS = 38
TOOLBAR_BUTTON_SIZE = 32
TOOLBAR_ICON_SIZE = 20
CONTEXT_BAR_CONTENT_HEIGHT = 32
CONTEXT_BAR_BUTTON_HEIGHT = 26
# Fields and text buttons match the height of a framed row of icon buttons.
CONTEXT_BAR_FIELD_HEIGHT = 30
CONTEXT_BAR_ICON_SIZE = 18
COLOR_SWATCH_SIZE = 24


def _flat_toolbutton_style(*, extra: str = "") -> str:
    return (
        "QToolButton {"
        " border: 1px solid transparent;"
        " border-radius: 6px;"
        " padding: 0px 9px;"
        f" color: {_P['text']};"
        " font-size: 13px;"
        " font-weight: 500;"
        "}"
        'QToolButton[iconOnly="true"] { padding: 0px; }'
        'QToolButton[primaryTool="true"] { padding: 0px; }'
        "QToolButton:hover {"
        f" background-color: {_P['hover']};"
        " border-color: transparent;"
        "}"
        "QToolButton:pressed {"
        f" background-color: {_P['pressed']};"
        " border-color: transparent;"
        "}"
        "QToolButton:checked {"
        f" background-color: {_P['checked_bg']};"
        f" border-color: {_P['checked_border']};"
        f" color: {_P['checked_text']};"
        "}"
        "QToolButton:focus {"
        f" border-color: {_P['accent']};"
        "}"
        "QToolButton:disabled {"
        f" color: {_P['text_faint']};"
        " background: transparent;"
        " border-color: transparent;"
        "}" + extra
    )


TOOLBAR_BUTTON_STYLE = _flat_toolbutton_style()

TOOLBAR_MENU_BUTTON_STYLE = _flat_toolbutton_style(
    extra=(
        "QToolButton { padding-right: 8px; }"
        "QToolButton::menu-button {"
        " subcontrol-origin: padding;"
        " subcontrol-position: top right;"
        " width: 14px;"
        " border: none;"
        " background: transparent;"
        "}"
        "QToolButton::menu-button:hover { background: transparent; }"
        "QToolButton::menu-button:pressed { background: transparent; }"
        "QToolButton::menu-indicator { image: none; width: 0px; height: 0px; }"
        "QToolButton::menu-arrow { image: none; width: 0px; height: 0px;"
        " border: none; background: transparent; }"
    )
)

# Outlined action button used inside the context options bar (e.g. Apply).
CONTEXT_ACTION_BUTTON_STYLE = (
    "QToolButton {"
    f" border: 1px solid {_P['border_strong']};"
    " border-radius: 6px;"
    " padding: 0px 12px;"
    f" background-color: {_P['surface_input']};"
    f" color: {_P['text']};"
    " font-size: 13px;"
    " font-weight: 500;"
    "}"
    "QToolButton:hover {"
    f" background-color: {_P['hover']};"
    f" border-color: {_P['accent']};"
    "}"
    "QToolButton:pressed {"
    f" background-color: {_P['pressed']};"
    f" border-color: {_P['accent']};"
    "}"
    "QToolButton:focus {"
    f" border-color: {_P['accent']};"
    "}"
    "QToolButton:disabled {"
    f" color: {_P['disabled_text']};"
    f" background-color: {_P['disabled_bg']};"
    f" border-color: {_P['disabled_border']};"
    "}"
)

__all__ = [
    "COLOR_SWATCH_SIZE",
    "CONTEXT_ACTION_BUTTON_STYLE",
    "CONTEXT_BAR_BUTTON_HEIGHT",
    "CONTEXT_BAR_CONTENT_HEIGHT",
    "CONTEXT_BAR_FIELD_HEIGHT",
    "CONTEXT_BAR_ICON_SIZE",
    "TOOLBAR_BUTTON_SIZE",
    "TOOLBAR_BUTTON_STYLE",
    "TOOLBAR_ICON_SIZE",
    "TOOLBAR_MENU_BUTTON_STYLE",
    "TOOLBAR_THICKNESS",
]

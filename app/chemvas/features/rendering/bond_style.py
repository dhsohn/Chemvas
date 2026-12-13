from __future__ import annotations

from chemvas.domain.document.bond_compatibility import incompatible_bond_style_reason

DOUBLE_STYLE_DEFAULT = "double"
DOUBLE_STYLE_CENTER = "double_center"
DOUBLE_STYLE_OUTER = "double_outer"
BOLD_STYLE_DEFAULT = "bold_in"
BOLD_STYLE_CENTER = "bold_center"
BOLD_STYLE_OUTER = "bold_out"
DOTTED_DOUBLE_STYLE_DEFAULT = "dotted_double"
DOTTED_DOUBLE_STYLE_CENTER = "dotted_double_center"
DOTTED_DOUBLE_STYLE_OUTER = "dotted_double_outer"

DOUBLE_STYLE_SEQUENCE = (
    DOUBLE_STYLE_DEFAULT,
    DOUBLE_STYLE_CENTER,
    DOUBLE_STYLE_OUTER,
)
# Center is recorded from native DoublePosition only. The plain-bond UI cycle
# stays on DOUBLE_STYLE_SEQUENCE and does not step through this token.
DOTTED_DOUBLE_STYLE_SEQUENCE = (
    DOTTED_DOUBLE_STYLE_DEFAULT,
    DOTTED_DOUBLE_STYLE_CENTER,
    DOTTED_DOUBLE_STYLE_OUTER,
)
BOLD_DOUBLE_STYLE_SEQUENCE = (
    BOLD_STYLE_DEFAULT,
    BOLD_STYLE_CENTER,
    BOLD_STYLE_OUTER,
)

# The default token can mean Auto in a retained native drawing.
PLAIN_DOUBLE_STYLES = frozenset((*DOUBLE_STYLE_SEQUENCE, "double_left"))
DOTTED_DOUBLE_STYLES = frozenset(DOTTED_DOUBLE_STYLE_SEQUENCE)
BOLD_DOUBLE_STYLES = frozenset(BOLD_DOUBLE_STYLE_SEQUENCE)
BOLD_BOND_STYLES = frozenset(BOLD_DOUBLE_STYLE_SEQUENCE)
STANDARD_BOND_STYLES = frozenset(
    {
        "single",
        "triple",
        *PLAIN_DOUBLE_STYLES,
    }
)


def is_plain_double_bond_style(style: str, order: int) -> bool:
    if order != 2:
        return False
    return style in PLAIN_DOUBLE_STYLES or style == "single"


def normalized_plain_double_style(style: str, order: int) -> str:
    if order == 2 and style in DOUBLE_STYLE_SEQUENCE:
        return style
    return DOUBLE_STYLE_DEFAULT


def is_bold_double_bond_style(style: str, order: int) -> bool:
    return order == 2 and style in BOLD_BOND_STYLES


def normalized_bold_double_style(style: str, order: int) -> str:
    if not is_bold_double_bond_style(style, order):
        return BOLD_STYLE_DEFAULT
    return style


def is_positionable_double_bond_style(style: str, order: int) -> bool:
    return is_plain_double_bond_style(style, order) or is_bold_double_bond_style(
        style, order
    )


def double_position_for_style(style: str, order: int) -> str:
    """Return the plain-double position token for either plain or bold families."""
    if is_bold_double_bond_style(style, order):
        return {
            BOLD_STYLE_DEFAULT: DOUBLE_STYLE_DEFAULT,
            BOLD_STYLE_CENTER: DOUBLE_STYLE_CENTER,
            BOLD_STYLE_OUTER: DOUBLE_STYLE_OUTER,
        }[normalized_bold_double_style(style, order)]
    return normalized_plain_double_style(style, order)


def bold_double_style_for_position(position_style: str) -> str:
    position = normalized_plain_double_style(position_style, 2)
    return {
        DOUBLE_STYLE_DEFAULT: BOLD_STYLE_DEFAULT,
        DOUBLE_STYLE_CENTER: BOLD_STYLE_CENTER,
        DOUBLE_STYLE_OUTER: BOLD_STYLE_OUTER,
    }[position]


def style_for_double_position(
    style: str, order: int, position_style: str
) -> str | None:
    """Preserve the plain/bold family while changing a double bond's position."""
    if not is_positionable_double_bond_style(style, order):
        return None
    position = normalized_plain_double_style(position_style, 2)
    if is_bold_double_bond_style(style, order):
        return bold_double_style_for_position(position)
    return position


def bold_double_style_for_style(style: str, order: int) -> str:
    """Apply Bold to an order-2 bond without discarding its current position."""
    if is_positionable_double_bond_style(style, order):
        return bold_double_style_for_position(double_position_for_style(style, order))
    return BOLD_STYLE_DEFAULT


def is_dotted_double_bond_style(style: str, order: int) -> bool:
    return order == 2 and style in DOTTED_DOUBLE_STYLES


def dotted_double_variant_for_style(style: str, order: int) -> str | None:
    if is_dotted_double_bond_style(style, order):
        return style
    if not is_plain_double_bond_style(style, order):
        return None
    variant = normalized_plain_double_style(style, order)
    if variant == DOUBLE_STYLE_DEFAULT:
        return DOTTED_DOUBLE_STYLE_DEFAULT
    if variant == DOUBLE_STYLE_OUTER:
        return DOTTED_DOUBLE_STYLE_OUTER
    return None


def base_plain_double_style_for_dotted_variant(style: str, order: int) -> str:
    variant = dotted_double_variant_for_style(style, order)
    if variant == DOTTED_DOUBLE_STYLE_OUTER:
        return DOUBLE_STYLE_OUTER
    if variant == DOTTED_DOUBLE_STYLE_CENTER:
        return DOUBLE_STYLE_CENTER
    return DOUBLE_STYLE_DEFAULT


def cycle_plain_bond_style(
    style: str,
    order: int,
    *,
    allow_double_variants: bool = True,
) -> tuple[str, int]:
    if style == "single" and order == 1:
        return DOUBLE_STYLE_DEFAULT, 2
    if is_plain_double_bond_style(style, order):
        if not allow_double_variants:
            return "single", 1
        current = normalized_plain_double_style(style, order)
        index = DOUBLE_STYLE_SEQUENCE.index(current)
        if index + 1 < len(DOUBLE_STYLE_SEQUENCE):
            return DOUBLE_STYLE_SEQUENCE[index + 1], 2
        return "single", 1
    if style == "triple" or order == 3:
        return "single", 1
    return "single", 1


_NATIVE_DOUBLE_SIDE = {
    DOUBLE_STYLE_DEFAULT: "Left",
    DOUBLE_STYLE_CENTER: "Center",
    DOUBLE_STYLE_OUTER: "Right",
}
_RECORDED_DOUBLE_SIDE = {value: key for key, value in _NATIVE_DOUBLE_SIDE.items()}


def native_double_position(style: str, order: int) -> str:
    """CDXML DoublePosition for an order-2 bond, using each family's side token."""
    if is_dotted_double_bond_style(style, order):
        plain = base_plain_double_style_for_dotted_variant(style, order)
    elif is_positionable_double_bond_style(style, order):
        plain = double_position_for_style(style, order)
    else:
        plain = DOUBLE_STYLE_DEFAULT
    return _NATIVE_DOUBLE_SIDE[plain]


def style_for_recorded_double_position(family: str, position: str | None) -> str | None:
    """Map an explicit DoublePosition, or None so a legacy default can stand."""
    plain = _RECORDED_DOUBLE_SIDE.get(position or "")
    if plain is None:
        return None
    if family == "plain":
        return plain
    if family == "bold":
        return bold_double_style_for_position(plain)
    if family == "dotted":
        # double_center has no dotted overlay variant. An explicit native
        # Center on a dotted family is the only way to record this style.
        if plain == DOUBLE_STYLE_CENTER:
            return DOTTED_DOUBLE_STYLE_CENTER
        return dotted_double_variant_for_style(plain, 2)
    return None


def style_for_existing_bond_overlay(
    existing_style: str,
    existing_order: int,
    requested_style: str,
    requested_order: int,
) -> tuple[str, int]:
    if requested_style in BOLD_BOND_STYLES:
        if existing_style == "double_either":
            return existing_style, existing_order
        if existing_order == 2:
            return bold_double_style_for_style(existing_style, existing_order), 2
        # Legacy single-Bold tokens now share one centered convention. Reapply
        # Bold without creating an invisible style toggle or an Undo entry.
        return (
            existing_style if existing_style in BOLD_BOND_STYLES else "bold_in"
        ), existing_order
    if requested_style == "dotted" and requested_order == 1:
        dotted_style = dotted_double_variant_for_style(existing_style, existing_order)
        if dotted_style is not None:
            return dotted_style, 2
        if existing_order == 2:
            return existing_style, existing_order
        return "dotted", 1
    if (
        requested_style == "single"
        and requested_order == 1
        and is_plain_double_bond_style(existing_style, existing_order)
    ):
        return "triple", 3
    return requested_style, requested_order


__all__ = [
    "BOLD_BOND_STYLES",
    "BOLD_DOUBLE_STYLES",
    "BOLD_DOUBLE_STYLE_SEQUENCE",
    "BOLD_STYLE_CENTER",
    "BOLD_STYLE_DEFAULT",
    "BOLD_STYLE_OUTER",
    "DOTTED_DOUBLE_STYLES",
    "DOTTED_DOUBLE_STYLE_CENTER",
    "DOTTED_DOUBLE_STYLE_DEFAULT",
    "DOTTED_DOUBLE_STYLE_OUTER",
    "DOTTED_DOUBLE_STYLE_SEQUENCE",
    "DOUBLE_STYLE_CENTER",
    "DOUBLE_STYLE_DEFAULT",
    "DOUBLE_STYLE_OUTER",
    "DOUBLE_STYLE_SEQUENCE",
    "PLAIN_DOUBLE_STYLES",
    "STANDARD_BOND_STYLES",
    "base_plain_double_style_for_dotted_variant",
    "bold_double_style_for_position",
    "bold_double_style_for_style",
    "cycle_plain_bond_style",
    "dotted_double_variant_for_style",
    "double_position_for_style",
    "incompatible_bond_style_reason",
    "is_bold_double_bond_style",
    "is_dotted_double_bond_style",
    "is_plain_double_bond_style",
    "is_positionable_double_bond_style",
    "native_double_position",
    "normalized_bold_double_style",
    "normalized_plain_double_style",
    "style_for_double_position",
    "style_for_existing_bond_overlay",
    "style_for_recorded_double_position",
]

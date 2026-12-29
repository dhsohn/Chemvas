"""Which bond styles and orders the editor can draw, edit, save and paste.

Saved-file reading is deliberately more lenient (see ``state_validation``) so
that legacy documents keep opening.
"""

from __future__ import annotations

from types import MappingProxyType

DEFAULT_BOND_STYLE_BY_ORDER = MappingProxyType({1: "single", 2: "double", 3: "triple"})

_ANY_ORDER = frozenset(DEFAULT_BOND_STYLE_BY_ORDER)
_ORDERS_BY_STYLE = {
    **dict.fromkeys(("single", "bold_in", "bold_center", "bold_out"), _ANY_ORDER),
    **dict.fromkeys(("wavy", "hash_plain", "wedge", "hash", "dotted"), frozenset((1,))),
    **dict.fromkeys(
        (
            "double",
            "double_center",
            "double_outer",
            "double_left",
            "double_either",
            "dotted_double",
            "dotted_double_center",
            "dotted_double_outer",
        ),
        frozenset((2,)),
    ),
    "triple": frozenset((3,)),
}


def incompatible_bond_style_reason(style: object, order: object) -> str | None:
    """None when an edit, native save or paste can keep this style and order."""
    if (
        isinstance(style, str)
        and type(order) is int
        and order in _ORDERS_BY_STYLE.get(style, ())
    ):
        return None
    if isinstance(style, str) and style in {"wedge", "hash"}:
        return "wedge/hash style requires order 1"
    if style == "double_either":
        return "double_either style requires order 2"
    if isinstance(style, str) and type(order) is int:
        return f"style {style!r} is incompatible with order {order}"
    return "style and order are not a supported bond combination"


__all__ = ["DEFAULT_BOND_STYLE_BY_ORDER", "incompatible_bond_style_reason"]

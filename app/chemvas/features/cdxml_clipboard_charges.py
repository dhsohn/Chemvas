"""Resolve imported charge labels and glyphs into editable selection marks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NoReturn

from chemvas.domain.document.cdxml_charge_edits import MARK_SYMBOLS
from chemvas.domain.document.cdxml_stereo_descriptors import has_native_radical
from chemvas.domain.document.marks import CHARGE_MARK_POLARITY
from chemvas.domain.elements import element_symbol
from chemvas.features.cdxml_native_writer import is_native_pure_element_label

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Mapping

    from chemvas.features.cdxml_live_membership import LiveNativeMembership

_GENERIC = re.compile(r"R[0-9]*|X|A|Q")
_KIND_BY_SYMBOL = {symbol: kind for kind, symbol in MARK_SYMBOLS.items()}
_SYMBOL_CHARGE = {
    symbol: CHARGE_MARK_POLARITY[kind] for kind, symbol in MARK_SYMBOLS.items()
}
_DEFAULT_OFFSET = (8.0, -8.0)
_SUFFIX = "Nothing was copied, so Cut will not delete the selection."
# Trailing signs a plain element may carry. Other charge-like characters make
# the label ambiguous; they are never stripped into a second mark.
_TRAILING_SIGN = {
    "+": 1,
    "＋": 1,
    "⁺": 1,
    "-": -1,
    "−": -1,
    "－": -1,
    "⁻": -1,
}
# Circled signs are a different mark kind from the plain ones. They are
# recognised so they are never left behind in an element label next to a mark.
_CIRCLED_SIGN = {"⊕": 1, "⨁": 1, "⊖": -1}
_CHARGE_GLYPHS = frozenset([*_TRAILING_SIGN, *_CIRCLED_SIGN, "±"])


@dataclass(slots=True)
class _MarkCharge:
    total: int = 0
    count: int = 0
    radicals: int = 0


def transfer_charges(
    payload: dict[str, Any],
    source: Mapping[str, Any],
    by_id: dict[str, ET.Element],
    annotations: Mapping[int, Mapping[str, int]],
    images: Mapping[str, Mapping[str, Any]],
    membership: LiveNativeMembership,
) -> dict[str, int]:
    """Update the detached payload and map replaced native images to their mark."""
    marks = payload["marks"]
    marked: dict[int, _MarkCharge] = {}
    for mark in marks:
        atom_id = mark.get("atom_id")
        if atom_id is None:
            continue
        totals = marked.setdefault(atom_id, _MarkCharge())
        kind = mark["mark_kind"]
        if kind == "radical":
            totals.radicals += 1
        if kind in CHARGE_MARK_POLARITY:
            totals.total += CHARGE_MARK_POLARITY[kind]
            totals.count += 1
    # Match by native identity. Unrelated images can share a glyph's pixels.
    graphics: dict[str, list[ET.Element]] = {}
    for identity in images:
        graphic = by_id.get(identity)
        if graphic is None or graphic.tag != "graphic":
            continue
        for ref in graphic.findall("represent"):
            target = ref.get("object")
            if target and ref.get("attribute") == "Charge":
                graphics.setdefault(target, []).append(graphic)
    replacements = {}
    for atom in payload["atoms"]:
        atom_id = atom["id"]
        native = source["atoms"].get(str(atom_id))
        if native is None:
            continue
        element = atom["element"]
        node = by_id.get(native)
        if node is None:
            _refuse(element, atom_id, "its native atom is missing from the source.")
        _refuse_native_extras(
            node,
            element,
            atom_id,
            stale_isotope=membership.dropped_baseline_chemistry(native),
        )
        charge = annotations.get(atom_id, {}).get("formal_charge", 0)
        totals = marked.get(atom_id, _MarkCharge())
        live = graphics.get(native, [])
        if live and totals.count:
            _refuse(
                element,
                atom_id,
                "its native charge glyph conflicts with a charge mark.",
            )
        if not charge:
            if live:
                _refuse(
                    element,
                    atom_id,
                    "a native charge glyph remains on an atom whose charge was cleared.",
                )
            continue
        if charge not in (-1, 1):
            _refuse(
                element,
                atom_id,
                f"its native charge {charge} is not a single plus or minus.",
            )
        _refuse_unplain_node(node, element, atom_id)
        atom["element"], circled = _element_for_signed_label(
            element, charge, node, atom_id, drawn_apart=bool(live or totals.count)
        )
        if totals.count:
            if totals.total != charge:
                _refuse(
                    element, atom_id, "its charge marks do not match the native charge."
                )
        else:
            graphic_id, kind, center = _placed_graphic(
                live, native, charge, images, element, atom_id, circled
            )
            if graphic_id is not None:
                replacements[graphic_id] = len(marks)
            dx, dy = (
                _DEFAULT_OFFSET
                if center is None
                else (center[0] - atom["x"], center[1] - atom["y"])
            )
            marks.append(
                dict(
                    kind="mark",
                    mark_kind=kind,
                    text=None,
                    atom_id=atom_id,
                    dx=dx,
                    dy=dy,
                    x=atom["x"] + dx,
                    y=atom["y"] + dy,
                )
            )
        _set_charge(atom, element, charge, totals.radicals)
    return replacements


def _refuse_native_extras(
    node: ET.Element, element: str, atom_id: int, *, stale_isotope: bool
) -> None:
    isotope = node.get("Isotope")
    # A retype drops Isotope on the next save. The baseline node still has it.
    if not stale_isotope and isotope not in (None, "", "0"):
        _refuse(
            element,
            atom_id,
            f"it has native isotope {isotope}, which the clipboard cannot store.",
        )
    if has_native_radical(node):
        _refuse(
            element,
            atom_id,
            f"it has native radical {node.get('Radical')}, which the clipboard cannot store.",
        )


def _refuse_unplain_node(node: ET.Element, element: str, atom_id: int) -> None:
    if (
        node.get("NodeType", "Element") != "Element"
        or node.find("fragment") is not None
        or node.find(".//n") is not None
        or _GENERIC.fullmatch(element)
    ):
        _refuse(
            element,
            atom_id,
            "its native charge is not a plain plus or minus on an element atom.",
        )


def _native_symbol(node: ET.Element) -> str:
    raw = node.get("Element", "6")
    if type(raw) is not str or not raw.isdigit():
        return ""
    return element_symbol(int(raw)) or ""


def _element_for_signed_label(
    label: str, charge: int, node: ET.Element, atom_id: int, *, drawn_apart: bool
) -> tuple[str, bool]:
    """Use the element when the label is that symbol plus the native charge.

    Returns the element label and whether its sign was circled. Anything else
    that still draws a charge sign is ambiguous and is refused before Cut, as
    is a sign in the label that a glyph or mark would draw a second time.
    Labels with no charge sign stay as they are.
    """
    if all(char not in _CHARGE_GLYPHS for char in label):
        return label, False
    tail = label[-1:]
    circled = tail in _CIRCLED_SIGN
    sign = _CIRCLED_SIGN[tail] if circled else _TRAILING_SIGN.get(tail)
    symbol = label[:-1]
    if not (
        sign == charge
        and symbol == _native_symbol(node)
        and is_native_pure_element_label(symbol)
    ):
        _refuse(label, atom_id, "its charge label is ambiguous.")
    if drawn_apart:
        _refuse(
            label,
            atom_id,
            "its charge sign would be drawn twice, by its label and by a charge mark.",
        )
    return symbol, circled


def _placed_graphic(
    graphics: list[ET.Element],
    native: str,
    charge: int,
    images: Mapping[str, Mapping[str, Any]],
    element: str,
    atom_id: int,
    circled: bool = False,
) -> tuple[str | None, str, tuple[float, float] | None]:
    if len(graphics) > 1:
        _refuse(
            element,
            atom_id,
            "it has several native charge glyphs; one mark would drop one.",
        )
    kind = ("circled_" if circled else "") + ("plus" if charge > 0 else "minus")
    if not graphics:
        return None, kind, None
    graphic = graphics[0]
    symbol = graphic.get("SymbolType", "")
    if (
        graphic.get("GraphicType") != "Symbol"
        or _SYMBOL_CHARGE.get(symbol) != charge
        or not _sole_charge_represent(graphic, native)
    ):
        _refuse(
            element,
            atom_id,
            "its native charge graphic is not a single plus or minus symbol.",
        )
    image = images[graphic.attrib["id"]]
    return graphic.attrib["id"], _KIND_BY_SYMBOL[symbol], _center(image)


def _sole_charge_represent(graphic: ET.Element, native: str) -> bool:
    children = list(graphic)
    if len(children) != 1 or children[0].tag != "represent":
        return False
    ref = children[0]
    return (
        ref.get("attribute") == "Charge"
        and ref.get("object") == native
        and list(graphic.iter()) == [graphic, ref]
    )


def _center(image: Mapping[str, Any]) -> tuple[float, float]:
    return (
        float(image["x"]) + float(image["width"]) / 2.0,
        float(image["y"]) + float(image["height"]) / 2.0,
    )


def _set_charge(atom: dict[str, Any], element: str, charge: int, radicals: int) -> None:
    expected: dict[str, int] = {}
    if charge:
        expected["formal_charge"] = charge
    if radicals:
        expected["radical_electrons"] = radicals
    current = {
        key: value for key, value in dict(atom.get("annotation") or {}).items() if value
    }
    if current and current != expected:
        _refuse(element, atom["id"], "its annotation conflicts with the native charge.")
    if expected:
        atom["annotation"] = expected


def _refuse(element: str, atom_id: int, detail: str) -> NoReturn:
    raise ValueError(f"Cannot copy {element} atom {atom_id}: {detail} {_SUFFIX}")

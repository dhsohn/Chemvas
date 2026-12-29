"""Qt-free CDXML bond metrics shared by native canvas layout and export paint.

BondSpacing is a percentage of the bond's actual B–E length. BondSpacingAbs is
that gap in points and applies when the bond element itself does not set
BondSpacing, even if a closer ancestor sets BondSpacing. Document BondLength
is not the spacing base.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Collection, Mapping

_MAX_BOND_METRIC = 1000.0
_DEFAULT_LINE_WIDTH = 0.6
_DEFAULT_HASH_SPACING = 2.5
_DEFAULT_BOND_SPACING = 18.0
_DEFAULT_BOLD_WIDTH = 2.0
_WEDGED_HASH_DISPLAYS = frozenset({"WedgedHashBegin", "WedgedHashEnd"})
_WEDGE_DISPLAYS = _WEDGED_HASH_DISPLAYS | {"WedgeBegin", "WedgeEnd"}
_SPACING_ORDERS = frozenset({1.5, 2.0, 2.5, 3.0})


@dataclass(frozen=True, slots=True)
class BondDimensions:
    """Effective dimensions independent of the current endpoint coordinates."""

    line_width: float
    hash_spacing: float
    bold_width: float
    spacing: tuple[str, float]

    def separation(self, length: float) -> float:
        """Gap between adjacent axes at the current B–E distance."""
        key, value = self.spacing
        return value if key == "BondSpacingAbs" else value * length / 100


def native_anchor(
    a: int, b: int, bound: Collection[int | None], neighbors: Mapping[int, set[int]]
) -> int | None:
    """Find the source fragment for a new bond, including a grown chain."""
    pending = [a, b]
    seen = set()
    while pending:
        atom = pending.pop()
        if atom in bound:
            return atom
        if atom not in seen:
            seen.add(atom)
            pending.extend(neighbors.get(atom, set()) - seen)
    return None


def _inherited_text(
    element: ET.Element,
    key: str,
    parents: Mapping[ET.Element, ET.Element],
) -> str | None:
    current: ET.Element | None = element
    while current is not None:
        if key in current.attrib:
            return current.attrib[key]
        current = parents.get(current)
    return None


def _positive_metric(value: float, key: str) -> float:
    if not math.isfinite(value) or not 0 < value <= _MAX_BOND_METRIC:
        raise ValueError(f"Invalid native bond {key}.")
    return value


def inherited_bond_metric(
    element: ET.Element,
    key: str,
    default: float,
    parents: Mapping[ET.Element, ET.Element],
) -> float:
    """Inherited ``key``, or ``default``, in ``(0, 1000]``."""
    return _parse_metric(_inherited_text(element, key, parents), key, default)


def _parse_metric(raw: str | None, key: str, default: float) -> float:
    if raw is None:
        return _positive_metric(default, key)
    try:
        parsed = float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid native bond {key}.") from exc
    return _positive_metric(parsed, key)


def _coordinates(raw: str) -> tuple[float, float]:
    parts = raw.split()
    if len(parts) != 2:
        raise ValueError("Invalid native bond endpoints.")
    x = float(parts[0])
    y = float(parts[1])
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("Invalid native bond endpoints.")
    return x, y


def _endpoint_length(bond: ET.Element, nodes: Mapping[str, ET.Element]) -> float:
    try:
        begin = nodes[bond.attrib["B"]]
        end = nodes[bond.attrib["E"]]
        x1, y1 = _coordinates(begin.attrib["p"])
        x2, y2 = _coordinates(end.attrib["p"])
    except (KeyError, ValueError) as exc:
        raise ValueError("Invalid native bond endpoints.") from exc
    return math.hypot(x2 - x1, y2 - y1)


def bond_line_separation(
    bond: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
    length: float,
) -> float:
    return resolve_bond_dimensions(bond, parents).separation(length)


def resolve_bond_dimensions(
    bond: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
) -> BondDimensions:
    """Resolve document defaults and local overrides once for every consumer."""
    line = hash_spacing = bold = absolute = percentage = None
    current: ET.Element | None = bond
    while current is not None:
        if line is None:
            line = current.get("LineWidth")
        if hash_spacing is None:
            hash_spacing = current.get("HashSpacing")
        if bold is None:
            bold = current.get("BoldWidth")
        if percentage is None:
            percentage = current.get("BondSpacing")
        if absolute is None:
            absolute = current.get("BondSpacingAbs")
        current = parents.get(current)

    # Only a percentage on the bond itself overrides inherited absolute spacing.
    use_absolute = absolute is not None and "BondSpacing" not in bond.attrib
    return BondDimensions(
        line_width=_parse_metric(line, "LineWidth", _DEFAULT_LINE_WIDTH),
        hash_spacing=_parse_metric(hash_spacing, "HashSpacing", _DEFAULT_HASH_SPACING),
        bold_width=_parse_metric(bold, "BoldWidth", _DEFAULT_BOLD_WIDTH),
        spacing=("BondSpacingAbs", _parse_metric(absolute, "BondSpacingAbs", 0))
        if use_absolute
        else (
            "BondSpacing",
            _parse_metric(percentage, "BondSpacing", _DEFAULT_BOND_SPACING),
        ),
    )


def resolved_native_bond_metrics(
    bond: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
    nodes: Mapping[str, ET.Element],
) -> dict[str, float]:
    """Per-bond canvas metrics. Spacing uses the actual B–E length."""
    return canvas_bond_metrics(
        resolve_bond_dimensions(bond, parents), _endpoint_length(bond, nodes)
    )


def canvas_bond_metrics(dims: BondDimensions, length: float) -> dict[str, float]:
    key, value = dims.spacing
    metrics = {
        "bond_line_width": dims.line_width,
        "bold_bond_width": dims.bold_width,
        "bond_spacing_px": dims.separation(length),
        "hash_spacing_px": dims.hash_spacing,
    }
    if key == "BondSpacing":
        metrics["spacing_percent"] = value
    return metrics


def _order_value(bond: ET.Element) -> float | None:
    try:
        return float(bond.get("Order", "1"))
    except ValueError:
        return None


def _uses_spacing(display: str, order: float | None) -> bool:
    if display in _WEDGE_DISPLAYS:
        return False
    return order is not None and order in _SPACING_ORDERS


def _uses_bold_width(display: str) -> bool:
    return display == "Bold" or display in _WEDGE_DISPLAYS


def inherited_transfer_bond_metrics(
    bond: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
    *,
    display: str | None = None,
    order: float | None = None,
) -> dict[str, float]:
    """Effective widths and spacing for paste, including implicit defaults.

    LineWidth is kept on every bond. HashSpacing is kept on wedged hashes and dots,
    BoldWidth on bold and wedge bonds, and the spacing unit on multiple bonds.
    ``display`` and ``order`` select those fields for a live style. Omitted,
    the bond element is used. Numbers stay inherited from the source, so a
    converted single keeps none of the baseline style fields.
    """
    dims = resolve_bond_dimensions(bond, parents)
    # A local percentage overrides an absolute gap, but malformed explicit
    # metadata must still fail before Cut can remove the source.
    if "BondSpacing" in bond.attrib and "BondSpacingAbs" in bond.attrib:
        inherited_bond_metric(bond, "BondSpacingAbs", 0, parents)
    shown = bond.get("Display", "Solid") if display is None else display
    resolved = _order_value(bond) if order is None else order
    metrics = {"LineWidth": dims.line_width}
    if (
        shown in _WEDGED_HASH_DISPLAYS
        or shown == "Dash"
        or (shown == "Solid" and resolved == 1.5)
    ):
        metrics["HashSpacing"] = dims.hash_spacing
    if _uses_bold_width(shown):
        metrics["BoldWidth"] = dims.bold_width
    if _uses_spacing(shown, resolved):
        key, value = dims.spacing
        metrics[key] = value
    return metrics

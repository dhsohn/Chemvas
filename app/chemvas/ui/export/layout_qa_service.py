from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast, override

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import (
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPicture,
    QTransform,
)
from PyQt6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItemGroup,
    QGraphicsLineItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsTextItem,
    QStyleOptionGraphicsItem,
)

from chemvas.domain.document import atom_shows_itself, bond_pair_key
from chemvas.domain.document.graph import (
    UNEVEN_LONG_RATIO,
    UNEVEN_MIN_BONDS,
    UNEVEN_SHORT_RATIO,
    bond_has_zero_length,
    uneven_bond_lengths,
)
from chemvas.features.rendering import overvalent_atom_ids
from chemvas.ui.annotations.arrows import ARROW_LABEL_ROLE
from chemvas.ui.canvas.graphics_items import ArrowPathItem, note_paint_scene_path
from chemvas.ui.export.export_scope import EXPORT_EXCLUDED_KINDS, item_export_bounds
from chemvas.ui.export.layout_spatial import (
    MAX_INTERSECTION_COMPLEXITY,
    MAX_INTERSECTION_ELEMENTS,
    MAX_LAYOUT_WORK_UNITS,
    MAX_TOTAL_PATH_ELEMENTS,
    layout_limit,
    overlapping_validated_bounds,
    validate_path,
)
from chemvas.ui.scene.scene_item_access import item_is_unavailable_for_scene_operation

if TYPE_CHECKING:
    from collections.abc import Iterator

    from chemvas.domain.document import MoleculeModel
    from chemvas.ui.scene.scene_render_context import SceneRenderContext

WARNING_CODES = (
    "arrow-structure-overlap",
    "atom-bond-overlap",
    "bond-bond-overlap",
    "charge-atom-overlap",
    "charge-bond-overlap",
    "coincident-atoms",
    "hidden-carbon",
    "invisible-bond",
    "obscured-bond",
    "outside-sheet",
    "overvalent-atom",
    "text-arrow-overlap",
    "text-bond-overlap",
    "text-shape-border-overlap",
    "text-text-overlap",
    "uneven-bond-length",
    "zero-length-bond",
)
_GEOMETRY_EPSILON = 0.01
_SHEET_EPSILON = 0.01
# Calibrated in ADR 0095 at the 20-unit default bond: a left-hand explicit
# NH2 leaves 5-11% of its bond painted and a right-hand NH2 wedge about 20%,
# while one ordinary label hides at most 41% and anchored labels leave >60%.
_OBSCURED_VISIBLE_FRACTION = 0.30
_OBSCURED_LABEL_SHARE = 0.50


def check_canvas_layout(canvas: Any, *, sheet_only: bool = False) -> dict[str, object]:
    return check_scene_layout(canvas.render_context, sheet_only=sheet_only)


def check_scene_layout(
    context: SceneRenderContext, *, sheet_only: bool = False
) -> dict[str, object]:
    paths = _molecular_bond_paths(context)
    warnings = _sheet_boundary_warnings(context, paths)
    if sheet_only:
        return _layout_report(warnings, sheet_only=True)
    entries = _collision_entries(context, paths)
    model = context.model
    warnings.extend(_graph_warnings(model, paths))
    warnings.extend(_obscured_bond_warnings(context, paths))
    warnings.extend(_drawing_warnings(context))
    warnings.extend(_collision_warnings(entries, model))
    return _layout_report(warnings, sheet_only=False)


@dataclass
class _CollisionEntry:
    ref: dict[str, object]
    path: QPainterPath
    element_count: int
    bounds: QRectF


def _collision_warnings(
    entries: list[_CollisionEntry], model: MoleculeModel
) -> Iterator[dict[str, object]]:
    """Validate the full candidate budget before intersecting painted paths."""
    candidates = []
    elements = 0
    complexity = 0
    for left, right in overlapping_validated_bounds(
        [entry.bounds for entry in entries]
    ):
        rule = _collision_rule(entries[left], entries[right], model)
        if rule is None:
            continue
        candidates.append((left, right, rule))
        if len(candidates) > MAX_LAYOUT_WORK_UNITS:
            raise layout_limit(f"layout work limit of {MAX_LAYOUT_WORK_UNITS}")
        left_count = entries[left].element_count
        right_count = entries[right].element_count
        elements += left_count + right_count
        complexity += left_count * right_count
    if elements > MAX_INTERSECTION_ELEMENTS:
        raise layout_limit(
            f"layout intersection limit of {MAX_INTERSECTION_ELEMENTS} path elements"
        )
    if complexity > MAX_INTERSECTION_COMPLEXITY:
        raise layout_limit(
            f"layout intersection-complexity limit of {MAX_INTERSECTION_COMPLEXITY}"
        )
    for left, right, (code, refs, message) in candidates:
        bounds = entries[left].path.intersected(entries[right].path).boundingRect()
        if bounds.width() > _GEOMETRY_EPSILON and bounds.height() > _GEOMETRY_EPSILON:
            yield _warning(code, refs, bounds, message)


def _collision_entries(
    context: SceneRenderContext, paths: list[tuple[list[int], QPainterPath]]
) -> list[_CollisionEntry]:
    entries: list[_CollisionEntry] = []
    total_elements = 0

    def add(ref: dict[str, object], path: QPainterPath) -> None:
        nonlocal total_elements
        count, bounds = validate_path(path)
        total_elements += count
        if total_elements > MAX_TOTAL_PATH_ELEMENTS:
            raise layout_limit(
                f"layout total-path limit of {MAX_TOTAL_PATH_ELEMENTS} elements"
            )
        if not path.isEmpty():
            entries.append(_CollisionEntry(ref, path, count, bounds))

    for atom_id, item in sorted(context.state.atom_graphics_state.atom_items.items()):
        if item.isVisible() and item.effectiveOpacity() > 0.0:
            add({"kind": "atom", "id": atom_id}, _atom_label_scene_path(item))
    for index, item in enumerate(context.state.scene_items("note_items")):
        if (
            not item_is_unavailable_for_scene_operation(item)
            and item.isVisible()
            and item.effectiveOpacity() > 0.0
        ):
            add({"kind": "note", "index": index}, note_paint_scene_path(item))
    arrows = [
        (index, item)
        for index, item in enumerate(context.state.scene_items("arrow_items"))
        if not item_is_unavailable_for_scene_operation(item)
    ]
    for index, arrow in arrows:
        for item in arrow.childItems():
            if item.data(0) != ARROW_LABEL_ROLE or not isinstance(
                item, QGraphicsTextItem
            ):
                continue
            if not item.isVisible() or item.effectiveOpacity() <= 0.0:
                continue
            side = item.data(1)
            if side not in {"above", "below"}:
                raise ValueError("Arrow label has no valid above/below side metadata.")
            add(
                {"kind": "arrow-label", "index": index, "side": side},
                note_paint_scene_path(item),
            )
    for atom_ids, path in paths:
        add({"kind": "bond", "atom_ids": atom_ids}, path)
    for index, item in enumerate(context.state.scene_items("mark_items")):
        if item_is_unavailable_for_scene_operation(item):
            continue
        metadata = item.data(1)
        if (
            isinstance(item, QGraphicsTextItem)
            and item.isVisible()
            and item.effectiveOpacity() > 0.0
            and isinstance(metadata, dict)
            and metadata.get("kind") in {"plus", "minus"}
            and type(metadata.get("atom_id")) is int
        ):
            add(
                {"kind": "mark", "index": index, "atom_id": metadata["atom_id"]},
                note_paint_scene_path(item),
            )
    for index, arrow in arrows:
        add({"kind": "arrow", "index": index}, _graphics_paint_scene_path(arrow))
    for index, item in enumerate(context.state.scene_items("shape_items")):
        if item_is_unavailable_for_scene_operation(item):
            continue
        border = _shape_border_scene_path(item)
        if border is not None:
            add({"kind": "shape", "index": index}, border)
    return entries


def _direction(model: MoleculeModel, center: int, first: int, second: int) -> int:
    """Return +1 for the same ray, -1 for opposite rays, 0 otherwise."""
    origin = model.atoms[center]
    a, b = model.atoms[first], model.atoms[second]
    ax, ay = a.x - origin.x, a.y - origin.y
    bx, by = b.x - origin.x, b.y - origin.y
    scale = math.hypot(ax, ay) * math.hypot(bx, by)
    if not scale or abs(ax * by - ay * bx) > 1e-9 * scale:
        return 0
    return 1 if ax * bx + ay * by > 0 else -1


def _graph_warnings(
    model: MoleculeModel, paths: list[tuple[list[int], QPainterPath]]
) -> list[dict[str, object]]:
    """Compare the graph with rendered ink, including edges missing from the scene."""
    warnings = []
    positions: dict[tuple[float, float], list[int]] = {}
    for atom_id, atom in sorted(model.atoms.items()):
        positions.setdefault((atom.x, atom.y), []).append(atom_id)
    for (x, y), ids in positions.items():
        if len(ids) > 1:
            warnings.append(
                _warning(
                    "coincident-atoms",
                    [{"kind": "atom", "id": i} for i in ids],
                    QRectF(x, y, 0, 0),
                    "Distinct atoms have identical coordinates.",
                )
            )

    painted = {(ids[0], ids[1]) for ids, _ in paths}
    adjacent: dict[int, list[tuple[int, bool]]] = {}
    for bond in model.bonds:
        if bond is None:
            continue
        a, b = bond_pair_key(bond.a, bond.b)
        simple = bond.order == 1 and bond.style == "single"
        adjacent.setdefault(a, []).append((b, simple))
        adjacent.setdefault(b, []).append((a, simple))
        if bond_has_zero_length(model, a, b):
            code, message = (
                "zero-length-bond",
                "Bond endpoints have identical coordinates.",
            )
        elif (a, b) not in painted:
            code, message = (
                "invisible-bond",
                "Bond has no visible stroke or fill. Check length and label placement.",
            )
        else:
            continue
        warnings.append(
            _warning(
                code,
                [{"kind": "bond", "atom_ids": [a, b]}],
                _segment_bounds(model, a, b),
                message,
            )
        )
    for atom_id, neighbors in adjacent.items():
        atom = model.atoms[atom_id]
        if len(neighbors) != 2 or atom_shows_itself(atom):
            continue
        (a, plain_a), (b, plain_b) = neighbors
        if plain_a and plain_b and _direction(model, atom_id, a, b) == -1:
            warnings.append(
                _warning(
                    "hidden-carbon",
                    [{"kind": "atom", "id": atom_id}],
                    QRectF(atom.x, atom.y, 0, 0),
                    "Two straight single bonds hide an implicit carbon. Bend the chain or label the atom.",
                )
            )
    return warnings


def _segment_bounds(model: MoleculeModel, a: int, b: int) -> QRectF:
    start, end = model.atoms[a], model.atoms[b]
    return QRectF(start.x, start.y, end.x - start.x, end.y - start.y).normalized()


def _obscured_bond_warnings(
    context: SceneRenderContext, paths: list[tuple[list[int], QPainterPath]]
) -> list[dict[str, object]]:
    """Measure how much of each bond axis its painted ink still covers.

    The renderer trims a bond at its endpoint labels, so the extent of the
    remaining ink along the axis shows what each label hides, whatever text
    it contains. Bonds without ink are left to ``invisible-bond``.
    """
    if not paths:
        return []
    model = context.model
    labelled = {
        atom_id
        for atom_id, item in context.state.atom_graphics_state.atom_items.items()
        if item.isVisible() and item.effectiveOpacity() > 0.0
    }
    if not labelled:
        return []
    shown = context.state.display_atom_positions
    dotted = {
        bond_pair_key(bond.a, bond.b)
        for bond in model.bonds
        if bond is not None and "dotted" in bond.style
    }
    warnings = []
    for (a, b), path in paths:
        if (a, b) in dotted or labelled.isdisjoint((a, b)):
            continue
        # Crowded branches are painted away from their stored coordinates.
        start_x, start_y = shown.get(a, (model.atoms[a].x, model.atoms[a].y))
        end_x, end_y = shown.get(b, (model.atoms[b].x, model.atoms[b].y))
        dx, dy = end_x - start_x, end_y - start_y
        length = math.hypot(dx, dy)
        if length <= _GEOMETRY_EPSILON:
            continue
        axis = QTransform().rotateRadians(-math.atan2(dy, dx))
        axis.translate(-start_x, -start_y)
        extent = axis.map(path).boundingRect()
        first = min(max(extent.left(), 0.0), length)
        last = max(min(extent.right(), length), first)
        visible = (last - first) / length
        if visible >= _OBSCURED_VISIBLE_FRACTION:
            continue
        culprits = [
            atom_id
            for atom_id, hidden in ((a, first), (b, length - last))
            if atom_id in labelled and hidden / length >= _OBSCURED_LABEL_SHARE
        ]
        if not culprits:
            continue
        warnings.append(
            _warning(
                "obscured-bond",
                [
                    *({"kind": "atom", "id": atom_id} for atom_id in culprits),
                    {"kind": "bond", "atom_ids": [a, b]},
                ],
                _segment_bounds(model, a, b),
                f"The bond's own atom label leaves only {visible:.0%} of it visible. "
                "For a hydride label such as NH2 or OH, omit explicit_label or "
                "type it as H2N or HO; otherwise lengthen the bond.",
            )
        )
    return warnings


def _drawing_warnings(context: SceneRenderContext) -> list[dict[str, object]]:
    """Report valence and bond-length outliers from the model alone."""
    model = context.model
    warnings = []
    # The editor's on-canvas policy, with its exemptions for aliases,
    # radicals, metals, dotted bonds and hypervalent elements.
    for atom_id in sorted(overvalent_atom_ids(model)):
        atom = model.atoms[atom_id]
        warnings.append(
            _warning(
                "overvalent-atom",
                [{"kind": "atom", "id": atom_id}],
                QRectF(atom.x, atom.y, 0, 0),
                "Bond orders exceed the usual valence for this element and charge. "
                "Check the bond orders, charge or element.",
            )
        )
    # Projected 3D rotations shorten bonds on purpose.
    perspective = context.state.atom_coords_3d_state.atom_coords_3d
    for a, b, ratio, median in uneven_bond_lengths(model, exempt_atoms=perspective):
        warnings.append(
            _warning(
                "uneven-bond-length",
                [{"kind": "bond", "atom_ids": [a, b]}],
                _segment_bounds(model, a, b),
                f"Bond is {ratio:.2f} times the median length {median:.1f} of "
                "its structure. Move an endpoint to draw it near the typical length.",
            )
        )
    return warnings


def _collision_rule(
    left: _CollisionEntry, right: _CollisionEntry, model: MoleculeModel
) -> tuple[str, list[dict[str, object]], str] | None:
    a, b = left.ref["kind"], right.ref["kind"]
    refs = [left.ref, right.ref]
    if a in {"atom", "note", "arrow-label"} and b in {"atom", "note", "arrow-label"}:
        message = (
            "Attached arrow label overlaps other text."
            if b == "arrow-label"
            else "Atom labels overlap."
            if a == b == "atom"
            else "Notes overlap."
            if a == b == "note"
            else "Atom label and note overlap."
        )
        return "text-text-overlap", refs, message
    if a == "atom" and b == "bond":
        if left.ref["id"] not in cast("list[int]", right.ref["atom_ids"]):
            return (
                "atom-bond-overlap",
                refs,
                "Atom label crosses a nonincident molecular bond.",
            )
    if a == b == "bond":
        left_ids = cast("list[int]", left.ref["atom_ids"])
        right_ids = cast("list[int]", right.ref["atom_ids"])
        start, end = left_ids
        shares_start = start in right_ids
        shares_end = end in right_ids
        if shares_start and shares_end:
            return None
        if shares_start or shares_end:
            center, first = (start, end) if shares_start else (end, start)
            second = right_ids[0] if right_ids[1] == center else right_ids[1]
            if _direction(model, center, first, second) != 1:
                return None
            message = "Bonds overlap along the same ray from their shared atom."
        else:
            message = "Molecular bonds overlap without a shared atom."
        return (
            "bond-bond-overlap",
            refs if left_ids < right_ids else refs[::-1],
            message,
        )
    if a == "atom" and b == "mark":
        return (
            "charge-atom-overlap",
            refs[::-1],
            "Attached charge glyph overlaps an atom label.",
        )
    if a == "bond" and b == "mark":
        return (
            "charge-bond-overlap",
            refs[::-1],
            "Attached charge glyph crosses a molecular bond.",
        )
    if a in {"atom", "bond"} and b == "arrow":
        message = (
            "Arrow crosses an atom label."
            if a == "atom"
            else "Arrow crosses a molecular bond."
        )
        return "arrow-structure-overlap", refs[::-1], message
    if a == "arrow-label" and b in {"bond", "arrow", "shape"}:
        code = "text-shape-border-overlap" if b == "shape" else f"text-{b}-overlap"
        return code, refs, "Attached arrow label crosses painted geometry."
    if a == "note" and b == "shape":
        return "text-shape-border-overlap", refs, "Note text crosses a shape border."
    if a == "note" and b == "arrow":
        return "text-arrow-overlap", refs, "Note text crosses an arrow stroke."
    return None


def _layout_report(
    warnings: list[dict[str, object]], *, sheet_only: bool
) -> dict[str, object]:
    containment = (
        "Visible atoms, bonds, notes, marks, arrows and attached labels, "
        "shapes, TS brackets, orbitals, ring fills and full image rectangles outside the sheet."
    )
    unchecked = [
        "Aesthetic quality, semantic label ownership, chemical correctness or stereochemical meaning.",
        "Final print-size readability; use the export readability guard separately.",
    ]
    obscured = (
        f"Painted bonds whose ink covers less than {_OBSCURED_VISIBLE_FRACTION:.0%} "
        f"of the axis between their atoms while one endpoint label hides at least "
        f"{_OBSCURED_LABEL_SHARE:.0%} of it; dotted bonds are exempt."
    )
    lengths = (
        f"Acyclic bonds and bonds of isolated rings of up to eight atoms shorter than "
        f"{UNEVEN_SHORT_RATIO:g} or longer than {UNEVEN_LONG_RATIO:g} times the median "
        "length of non-dotted bonds in the same connected structure."
    )
    if sheet_only:
        coverage = {
            "ok_meaning": "No visible content outside the sheet; collisions were not checked.",
            "checked": [containment],
            "not_checked": [
                *unchecked,
                "Molecular geometry, bond visibility, valence and bond lengths.",
                "All collision checks (--sheet-only).",
            ],
        }
    else:
        coverage = {
            "ok_meaning": "No warnings in the checked geometry, visibility, valence, bond-length, collision and sheet-boundary classes.",
            "checked": [
                "Visible atom, note and attached arrow-label ink pairs.",
                "Atom labels against nonincident molecular bonds; attached charges against all molecular bonds.",
                "Visible molecular bond paths against bonds with no shared atom.",
                "Coincident atom coordinates, collapsed or unpainted bonds, overlapping same-ray bonds and hidden straight-chain carbons.",
                obscured,
                "Atoms whose ordinary bond orders exceed the editor's conservative valence limits for their element and charge.",
                lengths,
                "Attached charge ink against all atom labels, including its own.",
                "Arrow strokes against atom labels and molecular bonds.",
                "Standalone note ink against arrow and line strokes.",
                "Attached arrow-label ink against molecular bonds and own or other arrow strokes.",
                "Notes and attached arrow-label ink against shape borders.",
                containment,
            ],
            "not_checked": [
                *unchecked,
                "Other pairs of bonds sharing an atom.",
                "Valence of radicals, hypervalent elements, unlisted charge states, aliases such as an explicit NH2 or OMe label, metals, and atoms bonded to an alias or metal or by a dotted bond.",
                f"Lengths of dotted bonds, of bonds in fused, bridged, spiro or larger rings, and in structures with fewer than {UNEVEN_MIN_BONDS} ordinary bonds or with perspective-rotated atoms.",
                "Whether a label that leaves enough of its bond visible is attached at the intended atom; dotted bonds under labels.",
                "Other collision pairs, including note-bond, arrow-arrow, charge-note and charge-arrow-label pairs.",
                "Collisions involving images, TS brackets, orbitals, ring fills and other standalone marks.",
                "Automatic list markers outside the collected text glyph runs in collision checks.",
            ],
        }

    warnings.sort(key=_warning_sort_key)
    counts = {code: 0 for code in (("outside-sheet",) if sheet_only else WARNING_CODES)}
    for warning in warnings:
        counts[str(warning["code"])] += 1
    return {
        "ok": not warnings,
        "warning_count": len(warnings),
        "counts": counts,
        "warnings": warnings,
        "coverage": coverage,
    }


def _sheet_boundary_warnings(
    context: SceneRenderContext, paths: list[tuple[list[int], QPainterPath]]
) -> list[dict[str, object]]:
    """Containment has no pairwise work and is shared by both check modes."""
    sheet = context.state.sheet_setup_state.rect.adjusted(
        -_SHEET_EPSILON, -_SHEET_EPSILON, _SHEET_EPSILON, _SHEET_EPSILON
    )
    warnings: list[dict[str, object]] = []

    def check(ref: dict[str, object], bounds: QRectF | None) -> None:
        if bounds is None or bounds.isNull():
            return
        if not all(math.isfinite(v) for v in bounds.getRect()):
            raise ValueError("Cannot measure non-finite native content bounds.")
        if not sheet.contains(bounds):
            warnings.append(
                _warning(
                    "outside-sheet",
                    [ref],
                    bounds,
                    "Visible content extends outside the sheet.",
                )
            )

    for atom_id, item in sorted(context.state.atom_graphics_state.atom_items.items()):
        check(
            {"kind": "atom", "id": atom_id}, _sheet_item_bounds(item, atom_label=True)
        )
    for atom_id, item in sorted(context.state.atom_graphics_state.atom_dots.items()):
        check({"kind": "atom", "id": atom_id}, _sheet_item_bounds(item))
    for atom_ids, path in paths:
        check({"kind": "bond", "atom_ids": atom_ids}, path.boundingRect())
    for kind, items in (
        ("note", context.state.scene_items("note_items")),
        ("mark", context.state.scene_items("mark_items")),
        ("arrow", context.state.scene_items("arrow_items")),
        ("shape", context.state.scene_items("shape_items")),
        ("ts_bracket", context.state.scene_items("ts_bracket_items")),
        ("orbital", context.state.scene_items("orbital_items")),
        ("ring", context.state.scene_items("ring_items")),
        ("image", context.state.scene_items("image_items")),
    ):
        for index, item in enumerate(items):
            if item_is_unavailable_for_scene_operation(item):
                continue
            ref: dict[str, object] = {"kind": kind, "index": index}
            check(ref, _sheet_item_bounds(item))
            if kind == "arrow":
                for child in item.childItems():
                    if child.data(0) != ARROW_LABEL_ROLE:
                        continue
                    side = child.data(1)
                    if side not in {"above", "below"}:
                        raise ValueError(
                            "Arrow label has no valid above/below side metadata."
                        )
                    check(
                        {"kind": "arrow-label", "index": index, "side": side},
                        _sheet_item_bounds(child),
                    )
    return warnings


def _sheet_item_bounds(item: Any, *, atom_label: bool = False) -> QRectF | None:
    if not item.isVisible() or item.effectiveOpacity() <= 0.0:
        return None
    if item.data(0) == "image":
        # Preserve the entire original image area, including transparent margins.
        return item_export_bounds(item)
    if isinstance(item, QGraphicsTextItem):
        path = (
            _atom_label_scene_path(item) if atom_label else note_paint_scene_path(item)
        )
        # Keep native text/export bounds, excluding the atom-label hit halo.
        # Notes retain their editable text box, including native list indentation.
        if path.isEmpty() and not _has_visible_list_marker(item):
            return None
        bounds = item_export_bounds(item)
        # Italic bearings and scripts can paint beyond Qt's text box.
        return bounds if path.isEmpty() else bounds.united(path.boundingRect())
    bounds = QRectF()
    if not isinstance(item, QGraphicsItemGroup):
        bounds = _graphics_paint_scene_path(item).boundingRect()
    for child in item.childItems():
        if child.data(0) in EXPORT_EXCLUDED_KINDS or child.data(0) == ARROW_LABEL_ROLE:
            continue
        child_bounds = _sheet_item_bounds(child)
        if child_bounds is not None:
            bounds = child_bounds if bounds.isNull() else bounds.united(child_bounds)
    return None if bounds.isNull() else bounds


def _has_visible_list_marker(item: QGraphicsTextItem) -> bool:
    # Qt paints list markers outside glyphRuns(), including empty list items.
    # Use its block formatting; do not reconstruct marker glyphs or positions.
    document = item.document()
    assert document is not None
    block = document.begin()
    while block.isValid():
        text_list = block.textList()
        if text_list is not None:
            brush = block.charFormat().foreground()
            color = (
                item.defaultTextColor()
                if brush.style() == Qt.BrushStyle.NoBrush
                else brush.color()
            )
            if color.alpha() > 0:
                return True
        block = block.next()
    return False


def _molecular_bond_paths(
    context: SceneRenderContext,
) -> list[tuple[list[int], QPainterPath]]:
    # A bond may have several painted pieces (parallel strokes, hashes, dots).
    # Report it once using stable document atom IDs, not its runtime slot.
    bond_paths = []
    for bond_id, items in sorted(context.state.bond_graphics_state.bond_items.items()):
        path = QPainterPath()
        for item in items:
            piece = _graphics_paint_scene_path(item)
            # A fully clipped wedge or bold strip can still have path
            # elements. A diagonal strip can even have a nonempty bounding
            # box, despite its outline folding back exactly onto itself.
            if isinstance(item, QGraphicsPolygonItem) and piece.simplified().isEmpty():
                continue
            path = path.united(piece)
        bond = context.model.bond_for_id(bond_id)
        if bond is not None and not path.isEmpty():
            bond_paths.append((sorted((bond.a, bond.b)), path))
    return bond_paths


class _AtomLabelPainter(QPainter):
    """Collect custom label paint runs without duplicating their layout rules."""

    def __init__(self, picture: QPicture) -> None:
        super().__init__(picture)
        self.text_path: QPainterPath | None = None

    @override
    def drawText(self, *args: Any) -> Any:
        point, text = args
        if self.text_path is None:
            self.text_path = QPainterPath()
            self.text_path.setFillRule(Qt.FillRule.WindingFill)
        if self.pen().color().alpha() > 0:
            self.text_path.addText(point, self.font(), text)

    @override
    def drawPath(self, path: QPainterPath) -> None:
        self.text_path = QPainterPath()
        if self.brush().color().alpha() > 0:
            self.text_path.addPath(path)


def _atom_label_scene_path(item: QGraphicsTextItem) -> QPainterPath:
    # The public paint entrypoint supplies positioned subscript/stacked runs.
    # Plain labels paint through Qt's C++ text engine instead; use its shaped
    # document glyphs just as for notes. Neither path includes the hit target.
    picture = QPicture()
    painter = _AtomLabelPainter(picture)
    try:
        item.paint(painter, QStyleOptionGraphicsItem(), None)
    finally:
        painter.end()
    if painter.text_path is not None:
        return item.mapToScene(painter.text_path)
    return note_paint_scene_path(item)


def _graphics_paint_scene_path(item: Any) -> QPainterPath:
    if not item.isVisible() or item.effectiveOpacity() <= 0.0:
        return QPainterPath()
    if isinstance(item, QGraphicsLineItem):
        path = QPainterPath(item.line().p1())
        path.lineTo(item.line().p2())
    elif isinstance(item, QGraphicsPolygonItem):
        path = QPainterPath()
        path.setFillRule(item.fillRule())
        path.addPolygon(item.polygon())
        path.closeSubpath()
    elif isinstance(item, QGraphicsEllipseItem):
        path = QPainterPath()
        path.addEllipse(item.rect())
    elif isinstance(item, QGraphicsRectItem):
        path = QPainterPath()
        path.addRect(item.rect())
    else:
        path = item.path()
    if isinstance(item, ArrowPathItem) and item.pen().dashPattern():
        shafts, path, head_pen = item.dashed_parts()
        painted = _stroke_path(shafts, item.pen()).united(_stroke_path(path, head_pen))
    else:
        painted = _stroke_path(path, item.pen())
    if not isinstance(item, QGraphicsLineItem):
        brush = item.brush()
        if brush.style() != Qt.BrushStyle.NoBrush and brush.color().alpha() > 0:
            painted = painted.united(path)
    return item.mapToScene(painted)


def _shape_border_scene_path(item: Any) -> QPainterPath | None:
    if not item.isVisible() or item.effectiveOpacity() <= 0.0:
        return None
    pen = item.pen()
    if pen.style() == Qt.PenStyle.NoPen or pen.color().alpha() == 0:
        return None
    return item.mapToScene(_stroke_path(item.path(), pen))


def _stroke_path(path: QPainterPath, pen: Any) -> QPainterPath:
    if pen.style() == Qt.PenStyle.NoPen or pen.color().alpha() == 0:
        return QPainterPath()
    validate_path(path)
    stroker = QPainterPathStroker()
    stroker.setWidth(max(float(pen.widthF()), _GEOMETRY_EPSILON))
    stroker.setCapStyle(pen.capStyle())
    stroker.setJoinStyle(pen.joinStyle())
    dash_pattern = pen.dashPattern()
    if dash_pattern:
        # Bound dash expansion before Qt allocates the painted stroke.
        period = sum(dash_pattern) * max(float(pen.widthF()), _GEOMETRY_EPSILON)
        if period <= 0 or path.length() / period * len(dash_pattern) > 100_000:
            raise layout_limit(
                "layout dashed-stroke limit of 100000 segments", containment_only=False
            )
        stroker.setDashPattern(dash_pattern)
        stroker.setDashOffset(pen.dashOffset())
    painted = stroker.createStroke(path)
    validate_path(painted)
    return painted


def _warning(
    code: str,
    items: list[dict[str, object]],
    bounds: QRectF,
    message: str,
) -> dict[str, object]:
    return {
        "code": code,
        "severity": "warning",
        "items": items,
        "bounds": [
            round(bounds.x(), 6),
            round(bounds.y(), 6),
            round(bounds.width(), 6),
            round(bounds.height(), 6),
        ],
        "message": message,
    }


def _warning_sort_key(warning: dict[str, object]) -> tuple[str, str]:
    return str(warning["code"]), repr(warning["items"])


__all__ = ["WARNING_CODES", "check_canvas_layout", "check_scene_layout"]

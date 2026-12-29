"""CDXML export: editable ChemDraw-compatible XML from the scene model.

Reads the actual SceneRenderContext model and scene items to produce native
CDXML fragments, nodes, bonds, graphics and text.  Receives the shared
ExportPlan for uniform coordinate/font/stroke scaling. Note text is owned by
``cdxml_note_text``; arrows, shapes and TS brackets by ``cdxml_graphics``;
colors, fonts and coordinates by ``cdxml_primitives``.

Only constructs with a substantiated native CDXML mapping are emitted.
Everything else raises CdxmlUnsupportedObjectError before any file is written.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

from chemvas.domain.atom_aliases import (
    AMBIGUOUS_ELEMENT_LABELS,
    ATOM_ALIAS_DEFINITIONS,
    alias_attachment_error,
    alias_attachment_for_bond,
)
from chemvas.domain.document import Bond, MoleculeModel, connected_atom_components
from chemvas.domain.document.cdxml_source import parse_native_xml
from chemvas.domain.elements import ATOMIC_NUMBERS
from chemvas.domain.isotopes import parse_isotope_label
from chemvas.features.annotations import CHARGE_MARK_TEXT, charge_mark_glyph
from chemvas.features.cdxml_native_transfer_policy import set_label_alignment
from chemvas.features.cdxml_native_writer import explicit_ambiguous_number
from chemvas.features.export import (
    LABEL_BINDING_FIELD_NAMES,
    LABEL_BINDING_MEANING_FIELDS,
    CdxmlDocumentaryContact,
    CdxmlTextLayoutReference,
    authorize_documentary_contact_for_export,
    reflow_cdxml_captions,
)
from chemvas.ui.annotations.arrows import ARROW_LABEL_ROLE
from chemvas.ui.annotations.shape_geometry import shape_stroke_width
from chemvas.ui.export.cdxml_graphics import (
    _SUPPORTED_ARROW_KINDS,
    _SUPPORTED_LINE_KINDS,
    _check_arrow,
    _check_shape,
    _check_ts_brackets,
    _emit_arrow_or_line,
    _emit_shape,
    _finite_rect,
    _item_touches,
    _line_element,
    _serialize_ts_brackets,
    _ts_bracket_reach,
)
from chemvas.ui.export.cdxml_note_text import (
    _check_note_box,
    _check_note_formatting,
    _emit_note,
    _emit_notes,
)
from chemvas.ui.export.cdxml_primitives import (
    _FACE_BOLD,
    _FACE_SUPERSCRIPT,
    CdxmlUnsupportedObjectError,
    _bbox_attr,
    _check_glyph_font_consistency,
    _ColorTable,
    _font_pixel_size,
    _font_size_attr,
    _FontTable,
    _IdAllocator,
    _indent_preserving_text,
    _pt_attr,
    _scale_coord,
    _text_ink_bounds,
    _uniform_scale,
    _validate_xml_text,
)
from chemvas.ui.export.export_scope import (
    EXPORT_EXCLUDED_KINDS,
    export_item_closure,
    item_export_bounds,
    visible_atom_ids,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QPainterPath, QTransform
    from PyQt6.QtWidgets import QGraphicsItem, QGraphicsLineItem, QGraphicsTextItem

    from chemvas.domain.atom_aliases import AtomAliasDefinition
    from chemvas.domain.document.groups import SceneGroup
    from chemvas.features.export import ExportPlan
    from chemvas.ui.export.cdxml_graphics import _Rect
    from chemvas.ui.scene.scene_render_context import SceneRenderContext

GroupsProvider = Mapping[int, "SceneGroup"]


# ── Atom label semantics ───────────────────────────────────────────────
#
# A drawn atom label is exported with chemistry only when its meaning is
# typed. The periodic table and isotope parser identify individual atoms. The
# abbreviations in ``_VERIFIED_FRAGMENTS`` have a fixed graph that is checked
# below at import time. Anything else - including the raw label ``Ar``, which
# may mean argon or an aryl group, and hydrogens drawn with an identifier
# such as ``H\u1d43`` - needs an explicit caller-supplied ``CdxmlLabelBinding``.
# Without one the export refuses; the label text, its colour, its neighbours
# and any legend are never used to guess the meaning.

# Superscript lowercase letters accepted as a hydrogen identifier (H\u1d43,
# H\u1d47, ...). Digits, signs and other marks are excluded so an identifier
# can never be read as an isotope or a charge.
_IDENTIFIER_SUPERSCRIPT_LETTERS = frozenset(
    "\u1d43\u1d47\u1d9c\u1d48\u1d49\u1da0\u1d4d\u02b0\u2071\u02b2\u1d4f\u02e1\u1d50"
    "\u207f\u1d52\u1d56\u02b3\u02e2\u1d57\u1d58\u1d5b\u02b7\u02e3\u02b8\u1dbb"
)


def _is_identifier_hydrogen(label: str) -> bool:
    return (
        len(label) >= 2
        and label[0] == "H"
        and all(char in _IDENTIFIER_SUPERSCRIPT_LETTERS for char in label[1:])
    )


@dataclass(frozen=True)
class _FragmentDefinition:
    """Internal graph of a contracted group label.

    ``atoms`` holds ``(atomic number, attached hydrogens)``. Atom 0 is the
    only atom bonded to the external connection point. ``bonds`` holds
    ``(first index, second index, order)``. ``layout`` places each atom in
    bond-length units: ``along`` points from the outside neighbour through
    the label position, ``side`` is perpendicular to it; atom 0 sits at the
    label position and the connection point at the neighbour position.
    ``charges`` holds ``(atom index, formal charge)`` for charged atoms only.
    """

    atoms: tuple[tuple[int, int], ...]
    bonds: tuple[tuple[int, int, int], ...]
    layout: tuple[tuple[float, float], ...]
    aryl: bool = False
    charges: tuple[tuple[int, int], ...] = ()


class _FragmentBuilder:
    """Lay out a contracted group with unit bonds, atom 0 at the origin.

    Angles are degrees in the ``(along, side)`` frame of _FragmentDefinition,
    so 0 points away from the outside neighbour.
    """

    def __init__(self, atomic_number: int, hydrogens: int, charge: int = 0) -> None:
        self._atoms: list[tuple[int, int]] = [(atomic_number, hydrogens)]
        self._bonds: list[tuple[int, int, int]] = []
        self._layout: list[tuple[float, float]] = [(0.0, 0.0)]
        self._charges: list[tuple[int, int]] = [(0, charge)] if charge else []

    def add(
        self,
        parent: int,
        atomic_number: int,
        hydrogens: int,
        angle: float,
        order: int = 1,
    ) -> int:
        along, side = self._layout[parent]
        radians = math.radians(angle)
        self._layout.append((along + math.cos(radians), side + math.sin(radians)))
        self._atoms.append((atomic_number, hydrogens))
        index = len(self._atoms) - 1
        self._bonds.append((parent, index, order))
        return index

    def benzene_ring(self, parent: int, angle: float, *, para_hydrogens: int) -> int:
        """Bond a Kekule C6 ring to ``parent`` at ``angle``; return its para carbon."""
        ring = [self.add(parent, 6, 0, angle)]
        for step in range(1, 6):
            ring.append(
                self.add(
                    ring[-1],
                    6,
                    para_hydrogens if step == 3 else 1,
                    angle - 60.0 + 60.0 * (step - 1),
                    order=2 if step % 2 else 1,
                )
            )
        self._bonds.append((ring[5], ring[0], 1))
        return ring[3]

    def build(self) -> _FragmentDefinition:
        return _FragmentDefinition(
            atoms=tuple(self._atoms),
            bonds=tuple(self._bonds),
            layout=tuple(self._layout),
            charges=tuple(self._charges),
        )


def _phenyl_layout() -> tuple[tuple[float, float], ...]:
    # Regular hexagon with circumradius 1 centred one bond length beyond the
    # ipso carbon, which is vertex 0.
    return tuple(
        (
            1.0 + math.cos(math.radians(180.0 + 60.0 * index)),
            math.sin(math.radians(180.0 + 60.0 * index)),
        )
        for index in range(6)
    )


def _para_fluorophenyl_layout() -> tuple[tuple[float, float], ...]:
    ring = _phenyl_layout()
    center = (1.0, 0.0)
    c3_x, c3_y = ring[3]
    dx, dy = c3_x - center[0], c3_y - center[1]
    length = math.hypot(dx, dy)
    if length <= 0.0 or not math.isfinite(length):
        raise RuntimeError("4-F-Ph layout is degenerate")
    ux, uy = dx / length, dy / length
    return (*ring, (c3_x + ux, c3_y + uy))


def _add_sulfonyl_oxygens(builder: _FragmentBuilder, sulfur: int, angle: float) -> None:
    builder.add(sulfur, 8, 0, angle + 90.0, order=2)
    builder.add(sulfur, 8, 0, angle - 90.0, order=2)


def _add_fluorines(builder: _FragmentBuilder, carbon: int, angle: float) -> None:
    for offset in (90.0, 0.0, -90.0):
        builder.add(carbon, 9, 0, angle + offset)


def _single_atom_group(atomic_number: int, hydrogens: int) -> _FragmentDefinition:
    return _FragmentBuilder(atomic_number, hydrogens).build()


def _ethyl() -> _FragmentDefinition:
    builder = _FragmentBuilder(6, 2)
    builder.add(0, 6, 3, 60.0)
    return builder.build()


def _isopropyl() -> _FragmentDefinition:
    builder = _FragmentBuilder(6, 1)
    builder.add(0, 6, 3, 60.0)
    builder.add(0, 6, 3, -60.0)
    return builder.build()


def _methoxy() -> _FragmentDefinition:
    builder = _FragmentBuilder(8, 0)
    builder.add(0, 6, 3, 60.0)
    return builder.build()


def _trifluoromethyl() -> _FragmentDefinition:
    builder = _FragmentBuilder(6, 0)
    _add_fluorines(builder, 0, 0.0)
    return builder.build()


def _methoxycarbonyl() -> _FragmentDefinition:
    builder = _FragmentBuilder(6, 0)
    builder.add(0, 8, 0, 60.0, order=2)
    ester_oxygen = builder.add(0, 8, 0, -60.0)
    builder.add(ester_oxygen, 6, 3, 0.0)
    return builder.build()


def _tert_butoxycarbonyl() -> _FragmentDefinition:
    builder = _FragmentBuilder(6, 0)
    builder.add(0, 8, 0, -60.0, order=2)
    ester_oxygen = builder.add(0, 8, 0, 60.0)
    quaternary = builder.add(ester_oxygen, 6, 0, 0.0)
    for angle in (90.0, 0.0, -90.0):
        builder.add(quaternary, 6, 3, angle)
    return builder.build()


def _acetoxy() -> _FragmentDefinition:
    builder = _FragmentBuilder(8, 0)
    carbonyl = builder.add(0, 6, 0, 60.0)
    builder.add(carbonyl, 8, 0, 120.0, order=2)
    builder.add(carbonyl, 6, 3, 0.0)
    return builder.build()


def _sulfonyl(*, oxy: bool, carbon_group: str) -> _FragmentDefinition:
    """``R-SO2-`` or ``R-SO2-O-`` with R methyl, trifluoromethyl or p-tolyl."""
    if oxy:
        builder = _FragmentBuilder(8, 0)
        sulfur, angle = builder.add(0, 16, 0, 60.0), 60.0
    else:
        builder = _FragmentBuilder(16, 0)
        sulfur, angle = 0, 0.0
    _add_sulfonyl_oxygens(builder, sulfur, angle)
    if carbon_group == "methyl":
        builder.add(sulfur, 6, 3, angle)
    elif carbon_group == "trifluoromethyl":
        _add_fluorines(builder, builder.add(sulfur, 6, 0, angle), angle)
    elif carbon_group == "p-tolyl":
        para = builder.benzene_ring(sulfur, angle, para_hydrogens=0)
        builder.add(para, 6, 3, angle)
    else:
        raise RuntimeError(f"unknown sulfonyl carbon group {carbon_group!r}")
    return builder.build()


def _triphenylphosphonio() -> _FragmentDefinition:
    builder = _FragmentBuilder(15, 0, charge=1)
    for angle in (-90.0, 0.0, 90.0):
        builder.benzene_ring(0, angle, para_hydrogens=1)
    return builder.build()


_TERT_BUTYL = _FragmentDefinition(
    atoms=((6, 0), (6, 3), (6, 3), (6, 3)),
    bonds=((0, 1, 1), (0, 2, 1), (0, 3, 1)),
    layout=((0.0, 0.0), (0.0, -1.0), (1.0, 0.0), (0.0, 1.0)),
)

# Registered aliases deliberately left without a graph, so they keep refusing:
# ``Ac`` and ``Ts`` are also element symbols (actinium, tennessine), and
# ``Ns`` does not say whether the nitro group is ortho or para.
_VERIFIED_FRAGMENTS: Mapping[str, _FragmentDefinition] = {
    # CH3-
    "Me": _FragmentDefinition(atoms=((6, 3),), bonds=(), layout=((0.0, 0.0),)),
    # CH3CH2-
    "Et": _ethyl(),
    # C6H5- (Kekule ring, ipso carbon first)
    "Ph": _FragmentDefinition(
        atoms=((6, 0), (6, 1), (6, 1), (6, 1), (6, 1), (6, 1)),
        bonds=((0, 1, 2), (1, 2, 1), (2, 3, 2), (3, 4, 1), (4, 5, 2), (5, 0, 1)),
        layout=_phenyl_layout(),
        aryl=True,
    ),
    # (CH3)3C-
    "tBu": _TERT_BUTYL,
    "t-Bu": _TERT_BUTYL,
    # (CH3)2CH-
    "i-Pr": _isopropyl(),
    # HO-, H2N-, HS-
    "OH": _single_atom_group(8, 1),
    "NH2": _single_atom_group(7, 2),
    "SH": _single_atom_group(16, 1),
    # CH3O-
    "OMe": _methoxy(),
    # F3C-
    "CF3": _trifluoromethyl(),
    # CH3OC(=O)-
    "CO2Me": _methoxycarbonyl(),
    # (CH3)3COC(=O)-
    "Boc": _tert_butoxycarbonyl(),
    # CH3C(=O)O-
    "OAc": _acetoxy(),
    # CH3SO2-, CH3SO2O-
    "Ms": _sulfonyl(oxy=False, carbon_group="methyl"),
    "OMs": _sulfonyl(oxy=True, carbon_group="methyl"),
    # CF3SO2-, CF3SO2O-
    "Tf": _sulfonyl(oxy=False, carbon_group="trifluoromethyl"),
    "OTf": _sulfonyl(oxy=True, carbon_group="trifluoromethyl"),
    # 4-CH3C6H4SO2O-
    "OTs": _sulfonyl(oxy=True, carbon_group="p-tolyl"),
    # (C6H5)3P+- : the alias registry makes PPh3 a phosphonium on carbon.
    "PPh3": _triphenylphosphonio(),
}

_CARBON_VALENCE = 4

# Accepted bonds plus attached hydrogens, by (atomic number, formal charge).
_FRAGMENT_VALENCES: Mapping[tuple[int, int], frozenset[int]] = {
    (6, 0): frozenset({4}),
    (7, 0): frozenset({3}),
    (8, 0): frozenset({2}),
    (9, 0): frozenset({1}),
    (15, 1): frozenset({4}),
    (16, 0): frozenset({2, 6}),
}

# Smallest drawn distance, in bond lengths, between two atoms of a group or
# between an atom and the connection point.
_MIN_FRAGMENT_SEPARATION = 0.5


def _fragment_bond_sums(name: str, definition: _FragmentDefinition) -> list[int]:
    """Validate bonds and connectivity; return each atom's bond-order sum."""
    count = len(definition.atoms)
    bond_sums = [0] * count
    bond_sums[0] += 1  # the single external attachment
    adjacency: list[set[int]] = [set() for _ in range(count)]
    for first, second, order in definition.bonds:
        if (
            not (0 <= first < count and 0 <= second < count)
            or first == second
            or order not in (1, 2, 3)
            or second in adjacency[first]
        ):
            raise RuntimeError(f"fragment '{name}' has an invalid bond")
        length = math.dist(definition.layout[first], definition.layout[second])
        if not math.isclose(length, 1.0, abs_tol=1e-9):
            raise RuntimeError(f"fragment '{name}' layout bond is not one bond length")
        adjacency[first].add(second)
        adjacency[second].add(first)
        bond_sums[first] += order
        bond_sums[second] += order
    reached, pending = {0}, [0]
    while pending:
        for neighbor in adjacency[pending.pop()] - reached:
            reached.add(neighbor)
            pending.append(neighbor)
    if len(reached) != count:
        raise RuntimeError(f"fragment '{name}' is not one connected group")
    return bond_sums


def _check_fragment_layout(name: str, definition: _FragmentDefinition) -> None:
    if len(definition.layout) != len(definition.atoms):
        raise RuntimeError(f"fragment '{name}' layout does not match its atoms")
    if math.dist(definition.layout[0], (0.0, 0.0)) > 1e-9:
        raise RuntimeError(f"fragment '{name}' atom 0 is not at the label position")
    points = (*definition.layout, (-1.0, 0.0))
    for index, point in enumerate(points):
        if not all(math.isfinite(value) for value in point):
            raise RuntimeError(f"fragment '{name}' layout is not finite")
        for other in points[index + 1 :]:
            if math.dist(point, other) < _MIN_FRAGMENT_SEPARATION:
                raise RuntimeError(f"fragment '{name}' layout has crowded atoms")


def _check_fragment_definition(
    name: str,
    definition: _FragmentDefinition,
    alias: AtomAliasDefinition,
) -> None:
    """Hold one group graph to valence, connectivity, charge and the alias."""
    if not definition.atoms:
        raise RuntimeError(f"fragment '{name}' has no atoms")
    _check_fragment_layout(name, definition)
    bond_sums = _fragment_bond_sums(name, definition)
    count = len(definition.atoms)
    charges = dict(definition.charges)
    invalid = [i for i, value in definition.charges if not 0 <= i < count or not value]
    if invalid or len(charges) != len(definition.charges):
        raise RuntimeError(f"fragment '{name}' has invalid atom charges")
    if sum(charges.values()) != alias.intrinsic_formal_charge:
        raise RuntimeError(
            f"fragment '{name}' net charge does not match its alias definition"
        )
    hydrogens = sum(count for _, count in definition.atoms)
    if alias.terminal_hydrogens is not None and hydrogens != alias.terminal_hydrogens:
        raise RuntimeError(
            f"fragment '{name}' hydrogens do not match its alias definition"
        )
    for index, (atomic_number, atom_hydrogens) in enumerate(definition.atoms):
        valences = _FRAGMENT_VALENCES.get((atomic_number, charges.get(index, 0)))
        if (
            valences is None
            or atom_hydrogens < 0
            or bond_sums[index] + atom_hydrogens not in valences
        ):
            raise RuntimeError(
                f"fragment '{name}' atom {index} does not satisfy its valence"
            )


def _check_fragment_definitions() -> None:
    """Every group graph must belong to a registered alias and be chemically whole."""
    for name, definition in _VERIFIED_FRAGMENTS.items():
        alias = ATOM_ALIAS_DEFINITIONS.get(name)
        if alias is None:
            raise RuntimeError(f"fragment '{name}' is not a registered atom alias")
        _check_fragment_definition(name, definition, alias)


_check_fragment_definitions()

# Explicit ``aryl_fragment`` identifiers only; not unbound atom aliases.
_BOUND_ARYL_FRAGMENTS: Mapping[str, _FragmentDefinition] = {
    "Ph": _VERIFIED_FRAGMENTS["Ph"],
    "4-F-Ph": _FragmentDefinition(
        atoms=((6, 0), (6, 1), (6, 1), (6, 0), (6, 1), (6, 1), (9, 0)),
        bonds=(
            (0, 1, 2),
            (1, 2, 1),
            (2, 3, 2),
            (3, 4, 1),
            (4, 5, 2),
            (5, 0, 1),
            (3, 6, 1),
        ),
        layout=_para_fluorophenyl_layout(),
        aryl=True,
    ),
}

_FLUORINE_VALENCE = 1


def _is_definition_int(value: object) -> bool:
    return type(value) is int


def _check_bound_aryl_definitions() -> None:
    """Validate bound-only aryl graphs at import time."""
    for name, definition in _BOUND_ARYL_FRAGMENTS.items():
        if not definition.aryl:
            raise RuntimeError(f"bound aryl '{name}' is not marked aryl")
        if not definition.atoms:
            raise RuntimeError(f"bound aryl '{name}' has no atoms")
        if len(definition.layout) != len(definition.atoms):
            raise RuntimeError(f"bound aryl '{name}' layout does not match its atoms")
        origin_along, origin_side = definition.layout[0]
        if not math.isclose(origin_along, 0.0, abs_tol=1e-9) or not math.isclose(
            origin_side, 0.0, abs_tol=1e-9
        ):
            raise RuntimeError(
                f"bound aryl '{name}' ipso layout origin is not at (0, 0)"
            )
        for along, side in definition.layout:
            if not all(math.isfinite(value) for value in (along, side)):
                raise RuntimeError(f"bound aryl '{name}' layout is not finite")
        ipso_atomic_number, ipso_hydrogens = definition.atoms[0]
        if not _is_definition_int(ipso_atomic_number) or ipso_atomic_number != 6:
            raise RuntimeError(f"bound aryl '{name}' ipso atom must be carbon")
        if not _is_definition_int(ipso_hydrogens) or ipso_hydrogens < 0:
            raise RuntimeError(f"bound aryl '{name}' ipso hydrogens are invalid")
        atom_count = len(definition.atoms)
        bond_sums = [0] * atom_count
        bond_sums[0] += 1  # the single external attachment at ipso carbon 0
        for first, second, order in definition.bonds:
            if not _is_definition_int(order) or order not in (1, 2, 3):
                raise RuntimeError(f"bound aryl '{name}' has an invalid bond order")
            if not _is_definition_int(first) or not _is_definition_int(second):
                raise RuntimeError(f"bound aryl '{name}' has invalid bond endpoints")
            if first < 0 or first >= atom_count or second < 0 or second >= atom_count:
                raise RuntimeError(f"bound aryl '{name}' bond endpoint out of range")
            if first == second:
                raise RuntimeError(f"bound aryl '{name}' has an invalid bond")
            bond_sums[first] += order
            bond_sums[second] += order
        for index, (atomic_number, hydrogens) in enumerate(definition.atoms):
            if not _is_definition_int(atomic_number) or not _is_definition_int(
                hydrogens
            ):
                raise RuntimeError(
                    f"bound aryl '{name}' atom {index} has invalid counts"
                )
            if hydrogens < 0:
                raise RuntimeError(
                    f"bound aryl '{name}' atom {index} has negative hydrogens"
                )
            if atomic_number == 6:
                if bond_sums[index] + hydrogens != _CARBON_VALENCE:
                    raise RuntimeError(
                        f"bound aryl '{name}' carbon {index} does not satisfy valence"
                    )
            elif atomic_number == 9:
                if bond_sums[index] + hydrogens != _FLUORINE_VALENCE:
                    raise RuntimeError(
                        f"bound aryl '{name}' fluorine does not satisfy valence"
                    )
            else:
                raise RuntimeError(
                    f"bound aryl '{name}' atom {index} has unsupported element"
                )


_check_bound_aryl_definitions()


def _bound_aryl_definition(name: str) -> _FragmentDefinition | None:
    if type(name) is not str:
        return None
    return _BOUND_ARYL_FRAGMENTS.get(name)


def _nickname_fragment_definition(name: str) -> _FragmentDefinition:
    if name in _VERIFIED_FRAGMENTS:
        return _VERIFIED_FRAGMENTS[name]
    definition = _bound_aryl_definition(name)
    if definition is None:
        raise KeyError(name)
    return definition


@dataclass(frozen=True)
class CdxmlLabelBinding:
    """Caller-supplied typed meaning for one drawn atom label.

    Bindings are passed to ``preflight_cdxml``/``serialize_cdxml`` by atom id.
    They are not stored in or read from the ``.cdxml`` document, and the
    exporter never creates one by itself. Only these meanings exist:

    - ``element_identity(symbol)``: the label is that element. Accepted when
      the label equals the symbol (``Ar`` as argon) or, for hydrogen, when it
      is ``H`` followed by superscript lowercase identifier letters.
    - ``generic_aryl()``: the label ``Ar`` is an unspecified aryl group.
    - ``aryl_fragment(name)``: applies only when the drawn label is exactly
      ``Ar``. It names the verified bound aryl fragment ``name`` (``Ph`` or
      ``4-F-Ph`` today). Identifiers are not read from legends. A literal
      ``4-F-Ph`` atom label always refuses; only ``Ar`` plus this binding can
      select ``4-F-Ph``.
    """

    meaning: str
    element: str | None = None
    fragment: str | None = None
    author_note: str | None = None

    @classmethod
    def element_identity(cls, symbol: str) -> CdxmlLabelBinding:
        return cls("element", element=symbol)

    @classmethod
    def generic_aryl(cls) -> CdxmlLabelBinding:
        return cls("generic_aryl")

    @classmethod
    def aryl_fragment(cls, name: str) -> CdxmlLabelBinding:
        return cls("aryl_fragment", fragment=name)

    @classmethod
    def aryl_label(cls, author_note: str) -> CdxmlLabelBinding:
        return cls("aryl_label", author_note=author_note)


LabelBindings = Mapping[int, CdxmlLabelBinding]
DocumentaryContacts = tuple[CdxmlDocumentaryContact, ...]


@dataclass(frozen=True)
class _LabelPlan:
    """How one exported atom becomes a CDXML node."""

    atomic_number: int | None = None
    isotope: tuple[str, int] | None = None
    fragment: str | None = None
    generic_nickname: str | None = None
    neighbor_id: int | None = None
    check_glyphs: bool = False
    documentary_aryl_note: str | None = None


_CHEMVAS_OBJECTTAG_PREFIX = "Chemvas."


# ── Supported bond encodings ───────────────────────────────────────────
#
# The renderer reads a bond's order before its style: ring templates (and
# structures placed by earlier versions) store order-2 and order-3 bonds with
# the generic "single" style, and those are drawn exactly like "double" and
# "triple".

_BOND_ORDER_SUPPORT = frozenset({1, 2, 3})

_SUPPORTED_BOND_STYLES = frozenset(
    {
        "single",
        "double",
        "double_center",
        "double_outer",
        "double_left",
        "triple",
        "wedge",
        "hash",
        "dotted",
        "wavy",
        "bold_in",
        "bold_out",
    }
)

# Required order for every supported style except the generic "single".
_STYLE_ORDER: dict[str, int] = {
    "double": 2,
    "double_center": 2,
    "double_outer": 2,
    "double_left": 2,
    "triple": 3,
    "wedge": 1,
    "hash": 1,
    "dotted": 1,
    "wavy": 1,
    "bold_in": 1,
    "bold_out": 1,
}

# Chemvas draws both stereo styles narrow at ``bond.a``, the end the MOL
# writer also treats as the stereocentre. The CDXML
# ``*Begin`` displays put the narrow end at the ``B`` node.
_STEREO_DISPLAY: dict[str, str] = {
    "wedge": "WedgeBegin",
    "hash": "WedgedHashBegin",
}

# Placeholder DoublePosition, resolved from the drawn lines of the bond.
_DOUBLE_SIDE = "side"

# ── Preflight checks ──────────────────────────────────────────────────


def _check_perspective_inactive(
    context: SceneRenderContext,
) -> None:
    coords_3d = context.state.atom_coords_3d_state.atom_coords_3d
    if not coords_3d:
        return
    model = context.model
    for atom_id, pt3 in coords_3d.items():
        if atom_id in model.atoms and not math.isclose(pt3[2], 0.0, abs_tol=1e-9):
            raise CdxmlUnsupportedObjectError(
                "perspective",
                f"atom {atom_id}",
                "perspective rendering changes visual geometry; "
                "disable perspective or flatten 3D coordinates first",
            )


def _bond_encoding(bond: Bond, bond_id: int) -> tuple[str | None, str | None]:
    """Return the bond's CDXML ``Display`` and ``DoublePosition``, or refuse.

    A ``_DOUBLE_SIDE`` position still has to be read from the scene.
    """
    if bond.style in {"dotted", "wavy", "bold_in", "bold_out"} and (
        type(bond.order) is not int or bond.order != 1
    ):
        raise CdxmlUnsupportedObjectError(
            "bond",
            str(bond_id),
            f"style {bond.style!r} requires order 1 as an exact integer, got {bond.order!r}",
        )
    if bond.style not in _SUPPORTED_BOND_STYLES:
        raise CdxmlUnsupportedObjectError(
            "bond",
            str(bond_id),
            f"style '{bond.style}' has no proved CDXML mapping",
        )
    if bond.order not in _BOND_ORDER_SUPPORT:
        raise CdxmlUnsupportedObjectError(
            "bond",
            str(bond_id),
            f"order {bond.order} is not supported",
        )
    expected_order = _STYLE_ORDER.get(bond.style)
    if expected_order is not None and bond.order != expected_order:
        raise CdxmlUnsupportedObjectError(
            "bond",
            str(bond_id),
            f"style '{bond.style}' requires order {expected_order}, "
            f"got order {bond.order}",
        )
    if bond.order == 2:
        return None, "Center" if bond.style == "double_center" else _DOUBLE_SIDE
    if bond.style in {"bold_in", "bold_out"}:
        return "Bold", None
    if bond.style == "wavy":
        return "Wavy", None
    return "Dash" if bond.style == "dotted" else _STEREO_DISPLAY.get(bond.style), None


def _resolved_bond_encoding(
    context: SceneRenderContext,
    bond: Bond,
    bond_id: int,
) -> tuple[str | None, str | None]:
    display, position = _bond_encoding(bond, bond_id)
    if bond.style in _STEREO_DISPLAY:
        _check_rendered_stereo_direction(context, bond, bond_id)
    if position == _DOUBLE_SIDE:
        position = _rendered_double_position(context, bond, bond_id)
    return display, position


# ── Rendered bond geometry ────────────────────────────────────────────


def _bond_axis(
    model: MoleculeModel,
    bond: Bond,
    bond_id: int,
    positions: dict[int, tuple[float, float]] | None = None,
) -> tuple[float, float, float, float]:
    a = model.atoms[bond.a]
    b = model.atoms[bond.b]
    ax, ay = positions.get(bond.a, (a.x, a.y)) if positions else (a.x, a.y)
    bx, by = positions.get(bond.b, (b.x, b.y)) if positions else (b.x, b.y)
    length = math.hypot(bx - ax, by - ay)
    if length <= 1e-9:
        raise CdxmlUnsupportedObjectError(
            "bond", str(bond_id), "a zero-length bond has no drawable direction"
        )
    return ax, ay, (bx - ax) / length, (by - ay) / length


def _axis_coords(
    axis: tuple[float, float, float, float],
    x: float,
    y: float,
) -> tuple[float, float]:
    """Distance along the bond from ``a`` and signed page-normal displacement.

    Scene and CDXML y both grow downward. The saved native witness names
    positive (-dy, dx) displacement Left; no screen-handedness guess is used.
    """
    ax, ay, ux, uy = axis
    return (x - ax) * ux + (y - ay) * uy, ux * (y - ay) - uy * (x - ax)


def _scene_line(item: QGraphicsLineItem) -> tuple[float, float, float, float]:
    line = item.line()
    p1 = item.mapToScene(line.p1())
    p2 = item.mapToScene(line.p2())
    return p1.x(), p1.y(), p2.x(), p2.y()


def _rendered_double_position(
    context: SceneRenderContext,
    bond: Bond,
    bond_id: int,
) -> str:
    """Measure default double strokes against their displayed bond axis."""
    from PyQt6.QtWidgets import QGraphicsLineItem

    items = context.state.bond_graphics_state.bond_items.get(bond_id) or []
    if len(items) != 2 or not all(
        isinstance(item, QGraphicsLineItem) for item in items
    ):
        raise CdxmlUnsupportedObjectError(
            "bond", str(bond_id), "the drawn double bond lines could not be read"
        )
    axis = _bond_axis(
        context.model, bond, bond_id, context.state.display_atom_positions
    )
    offsets: list[float] = []
    for item in items:
        x1, y1, x2, y2 = _scene_line(item)
        offsets.append(_axis_coords(axis, (x1 + x2) / 2, (y1 + y2) / 2)[1])
    on_axis, beside = sorted(offsets, key=abs)
    if abs(beside) > 1e-6 and math.isclose(on_axis, -beside, abs_tol=1e-6):
        return "Center"
    if abs(beside) <= 1e-6 or abs(on_axis) > abs(beside) * 0.25:
        raise CdxmlUnsupportedObjectError(
            "bond",
            str(bond_id),
            "the drawn double bond is not one axis line with one side line",
        )
    # Native SaveAs/SVG witness: positive page-y normal is CDXML Left.
    return "Left" if beside > 0 else "Right"


def _check_rendered_stereo_direction(
    context: SceneRenderContext,
    bond: Bond,
    bond_id: int,
) -> None:
    """Refuse unless the drawn wedge or hash is narrow at ``bond.a``.

    Compares the drawn width nearest each endpoint: the wedge's apex against
    its base, or the first hash stroke against the last.
    """
    from PyQt6.QtWidgets import QGraphicsLineItem, QGraphicsPolygonItem

    axis = _bond_axis(context.model, bond, bond_id)
    # (distance along the bond, drawn width) for each cross-section
    sections: list[tuple[float, float]] = []
    for item in context.state.bond_graphics_state.bond_items.get(bond_id) or []:
        if bond.style == "wedge" and isinstance(item, QGraphicsPolygonItem):
            polygon = item.mapToScene(item.polygon())
            for index in range(len(polygon)):
                point = polygon[index]
                along, offset = _axis_coords(axis, point.x(), point.y())
                sections.append((along, abs(offset)))
        elif bond.style == "hash" and isinstance(item, QGraphicsLineItem):
            x1, y1, x2, y2 = _scene_line(item)
            along, _ = _axis_coords(axis, (x1 + x2) / 2, (y1 + y2) / 2)
            sections.append((along, math.hypot(x2 - x1, y2 - y1)))
        else:
            sections.clear()
            break
    if len(sections) >= 2:
        narrow = min(sections, key=lambda section: section[0])[1]
        wide = max(sections, key=lambda section: section[0])[1]
        if narrow < wide:
            return
    raise CdxmlUnsupportedObjectError(
        "bond",
        str(bond_id),
        f"the drawn {bond.style} bond could not be shown to be narrow at its "
        "stored start atom",
    )


def _refuse_atom(atom_id: int | str, reason: str) -> CdxmlUnsupportedObjectError:
    return CdxmlUnsupportedObjectError("atom", str(atom_id), reason)


def _resolve_label_plan(
    model: MoleculeModel,
    atom_id: int,
    label_bindings: LabelBindings | None,
) -> _LabelPlan:
    """Return the typed meaning of an atom label, or refuse."""
    label = model.atoms[atom_id].element
    binding = label_bindings.get(atom_id) if label_bindings else None
    if binding is not None:
        return _bound_label_plan(model, atom_id, label, binding, label_bindings)
    if label in _VERIFIED_FRAGMENTS:
        return _LabelPlan(
            fragment=label,
            neighbor_id=_group_label_attachment(model, atom_id, label, label_bindings),
        )
    if label in ATOM_ALIAS_DEFINITIONS:
        raise _refuse_atom(
            atom_id,
            f"label '{label}' is an atom alias (abbreviation) without a verified "
            "CDXML fragment definition, not a pure element",
        )
    if label in AMBIGUOUS_ELEMENT_LABELS:
        raise _refuse_atom(
            atom_id,
            f"label '{label}' is ambiguous (the element or a drawn group) and the "
            "document carries no typed meaning for it; the exporter does not "
            "guess from text, colour, neighbours or legends",
        )
    if _is_identifier_hydrogen(label):
        raise _refuse_atom(
            atom_id,
            f"label '{label}' reads as a hydrogen with an identifier, but no typed "
            "element-identity binding was supplied for it; blocked until that "
            "meaning is supplied",
        )
    isotope = parse_isotope_label(label)
    if isotope is not None:
        symbol, _ = isotope
        return _LabelPlan(atomic_number=ATOMIC_NUMBERS[symbol], isotope=isotope)
    z = ATOMIC_NUMBERS.get(label)
    if z is None:
        raise _refuse_atom(atom_id, f"label '{label}' is not a pure element symbol")
    return _LabelPlan(atomic_number=z)


def _bound_label_plan(
    model: MoleculeModel,
    atom_id: int,
    label: str,
    binding: object,
    label_bindings: LabelBindings | None = None,
) -> _LabelPlan:
    if not isinstance(binding, CdxmlLabelBinding):
        raise _refuse_atom(atom_id, "label binding must be a CdxmlLabelBinding")
    _check_binding_fields(atom_id, binding)
    if label in ATOM_ALIAS_DEFINITIONS:
        raise _refuse_atom(
            atom_id,
            f"label '{label}' is an atom alias; a label binding cannot override "
            "the alias registry",
        )
    if binding.meaning == "element":
        symbol = binding.element
        z = ATOMIC_NUMBERS.get(symbol) if isinstance(symbol, str) else None
        if z is None:
            raise _refuse_atom(
                atom_id, f"bound element '{symbol}' is not a pure element symbol"
            )
        if label == symbol:
            return _LabelPlan(atomic_number=z)
        if symbol == "H" and _is_identifier_hydrogen(label):
            return _LabelPlan(atomic_number=z, check_glyphs=True)
        raise _refuse_atom(
            atom_id, f"label '{label}' does not match bound element '{symbol}'"
        )
    if binding.meaning in ("generic_aryl", "aryl_fragment"):
        if label not in AMBIGUOUS_ELEMENT_LABELS:
            raise _refuse_atom(
                atom_id,
                f"an aryl binding applies only to the label 'Ar', not '{label}'",
            )
        if binding.meaning == "generic_aryl":
            neighbor_id = _check_generic_aryl_connections(model, atom_id)
            return _LabelPlan(generic_nickname="ARY", neighbor_id=neighbor_id)
        fragment = binding.fragment
        definition = _bound_aryl_definition(fragment) if type(fragment) is str else None
        if fragment is None or definition is None or not definition.aryl:
            raise _refuse_atom(
                atom_id,
                f"bound fragment {fragment!r} has no verified aryl fragment definition",
            )
        return _LabelPlan(
            fragment=fragment,
            neighbor_id=_group_label_attachment(model, atom_id, label, label_bindings),
        )
    if binding.meaning == "aryl_label":
        if label != "Ar":
            raise _refuse_atom(
                atom_id,
                f"an aryl_label binding applies only to the label 'Ar', not '{label}'",
            )
        note = binding.author_note
        if type(note) is not str or not note:
            raise _refuse_atom(
                atom_id,
                "aryl_label binding needs a non-empty author_note string",
            )
        _validate_xml_text(note, "atom", str(atom_id))
        annotation = model.atom_annotation_for(atom_id) or {}
        if annotation.get("formal_charge", 0) != 0:
            raise _refuse_atom(
                atom_id,
                "aryl_label export refuses atoms with a formal charge annotation",
            )
        if annotation.get("radical_electrons", 0) != 0:
            raise _refuse_atom(
                atom_id,
                "aryl_label export refuses atoms with a radical annotation",
            )
        return _LabelPlan(documentary_aryl_note=note)
    raise _refuse_atom(atom_id, f"unknown label binding meaning {binding.meaning!r}")


def _check_binding_fields(atom_id: int, binding: CdxmlLabelBinding) -> None:
    """Refuse a binding whose fields contradict or do not fit its meaning.

    A binding is the caller's explicit statement of meaning, so a field that
    the meaning does not use, a missing field, or a value that is not exactly
    a ``str`` is refused rather than dropped or converted.
    """
    meaning = binding.meaning
    if type(meaning) is not str or meaning not in LABEL_BINDING_MEANING_FIELDS:
        raise _refuse_atom(atom_id, f"unknown label binding meaning {meaning!r}")
    required = LABEL_BINDING_MEANING_FIELDS[meaning]
    for field_name in LABEL_BINDING_FIELD_NAMES:
        value = getattr(binding, field_name)
        if field_name not in required:
            if value is not None:
                raise _refuse_atom(
                    atom_id,
                    f"label binding '{meaning}' takes no {field_name} field "
                    f"(got {value!r}); conflicting or extra fields are refused",
                )
        elif type(value) is not str:
            raise _refuse_atom(
                atom_id,
                f"label binding '{meaning}' needs its {field_name} field as a str, "
                f"got {type(value).__name__} {value!r}",
            )
        elif not value:
            raise _refuse_atom(
                atom_id,
                f"label binding '{meaning}' needs a non-empty {field_name} string",
            )


def _require_supported_element_neighbor(
    model: MoleculeModel,
    neighbor_id: int,
    group_atom_id: int,
    group_label: str,
    label_bindings: LabelBindings | None,
) -> None:
    """Refuse unless ``neighbor_id`` is an unbound supported element export."""
    neighbor = model.atoms.get(neighbor_id)
    if neighbor is None or neighbor_id == group_atom_id:
        raise _refuse_atom(
            group_atom_id,
            f"group label '{group_label}' has no drawable attachment direction",
        )
    if label_bindings and neighbor_id in label_bindings:
        raise _refuse_atom(
            group_atom_id,
            f"group label '{group_label}' is attached through a stereo bond to "
            f"atom {neighbor_id}, which carries a typed label binding; only an "
            "unbound supported element symbol at bond.a is accepted for this batch",
        )
    plan = _resolve_label_plan(model, neighbor_id, None)
    if plan.atomic_number is None:
        raise _refuse_atom(
            group_atom_id,
            f"group label '{group_label}' is attached through a stereo bond "
            f"to atom {neighbor_id}, which does not export as a pure element",
        )


_BOUND_4F_PH_FRAGMENT = "4-F-Ph"


def _is_bound_para_fluorophenyl_aryl(
    atom_id: int,
    label: str,
    label_bindings: LabelBindings | None,
) -> bool:
    """True only for drawn ``Ar`` with ``aryl_fragment('4-F-Ph')`` on ``atom_id``."""
    if label != "Ar" or label_bindings is None:
        return False
    binding = label_bindings.get(atom_id)
    if not isinstance(binding, CdxmlLabelBinding):
        return False
    if binding.meaning != "aryl_fragment" or binding.fragment != _BOUND_4F_PH_FRAGMENT:
        return False
    definition = _bound_aryl_definition(_BOUND_4F_PH_FRAGMENT)
    return definition is not None and definition.aryl


def _check_generic_aryl_connections(model: MoleculeModel, atom_id: int) -> int | None:
    """Validate the explicit generic aryl binding and its shared attachment.

    The visible Ar nickname contains the documented ARY query, never argon.
    The source node remains the endpoint of each outer bond.
    """
    attached = [
        (bond_id, bond)
        for bond_id, bond in enumerate(model.bonds)
        if bond is not None and atom_id in (bond.a, bond.b)
    ]
    if len(attached) > 2:
        raise _refuse_atom(atom_id, "generic aryl supports at most two connections")
    annotation = model.atom_annotation_for(atom_id) or {}
    if any(annotation.get(key, 0) for key in ("formal_charge", "radical_electrons")):
        raise _refuse_atom(
            atom_id, "group label 'Ar' has a charge or radical annotation"
        )
    for bond_id, bond in attached:
        if (
            type(bond.order) is not int
            or bond.order != 1
            or bond.style not in {"single", "wedge", "hash", "dotted"}
        ):
            raise _refuse_atom(
                atom_id,
                f"group label 'Ar' is attached by bond {bond_id} with order "
                f"{bond.order} and style '{bond.style}'; only exact integer order 1 "
                "single, wedge, hash or dotted connections are supported",
            )
        _bond_axis(model, bond, bond_id)
    if not attached:
        return None
    bond = attached[0][1]
    return bond.b if bond.a == atom_id else bond.a


def _group_label_attachment(
    model: MoleculeModel,
    atom_id: int,
    label: str,
    label_bindings: LabelBindings | None = None,
) -> int:
    """The neighbour of a contracted group label, or refuse.

    A group label stands for a fixed set of electrons and one connection
    point, so it needs exactly one attachment bond and no charge or radical
    annotation. The connection point is never guessed.

    Unbound ``Ph``, ``OH`` and bound ``Ar`` with ``aryl_fragment('4-F-Ph')`` may attach
    through one order-1 wedge or hash bond only at the wide end (``bond.b``);
    the narrow stereocentre at ``bond.a`` must be an unbound supported pure
    element (no typed label binding on ``bond.a``). Other fixed ``Ar`` fragments
    and every other verified alias still require a plain single bond. The alias
    registry's own attachment contract is enforced last, so ``PPh3`` (a
    phosphonium) also needs a carbon neighbour and no charge or radical record.
    Generic aryl uses _check_generic_aryl_connections instead; it is a query,
    not a fixed fragment.
    """
    attached = [
        (bond_id, bond)
        for bond_id, bond in enumerate(model.bonds)
        if bond is not None and atom_id in (bond.a, bond.b)
    ]
    if len(attached) != 1:
        raise _refuse_atom(
            atom_id,
            f"group label '{label}' needs exactly one attachment bond, found "
            f"{len(attached)}; multiple or missing attachments have no verified "
            "connection points",
        )
    bond_id, bond = attached[0]
    annotation = model.atom_annotation_for(atom_id) or {}
    if any(annotation.get(key, 0) for key in ("formal_charge", "radical_electrons")):
        raise _refuse_atom(
            atom_id,
            f"group label '{label}' has a charge or radical annotation, which "
            "conflicts with the fixed electron count of the group",
        )

    is_wide_stereo_group = (
        bond.style in _STEREO_DISPLAY
        and bond.order == 1
        and (
            label in {"Ph", "OH"}
            or _is_bound_para_fluorophenyl_aryl(atom_id, label, label_bindings)
        )
    )
    if is_wide_stereo_group:
        if atom_id != bond.b:
            raise _refuse_atom(
                atom_id,
                f"group label '{label}' on bond {bond_id} must sit at the wide end "
                "(bond.b); the narrow stereocentre stays at bond.a",
            )
        neighbor_id = bond.a
    elif bond.order != 1 or bond.style != "single":
        raise _refuse_atom(
            atom_id,
            f"group label '{label}' is attached by bond {bond_id} with order "
            f"{bond.order} and style '{bond.style}'; only an ordinary single "
            "attachment bond is supported (no double, triple, wedge or hash)",
        )
    else:
        neighbor_id = bond.b if bond.a == atom_id else bond.a

    atom, neighbor = model.atoms[atom_id], model.atoms.get(neighbor_id)
    attachment = alias_attachment_for_bond(model, atom_id, bond)
    if (
        attachment is None
        or neighbor is None
        or neighbor_id == atom_id
        or math.hypot(atom.x - neighbor.x, atom.y - neighbor.y) <= 1e-9
    ):
        raise _refuse_atom(
            atom_id,
            f"group label '{label}' has no drawable attachment direction",
        )
    if is_wide_stereo_group:
        _require_supported_element_neighbor(
            model, neighbor_id, atom_id, label, label_bindings
        )
    contract_error = alias_attachment_error(
        label,
        atom_id=atom_id,
        attachments=(attachment,),
        annotation=model.atom_annotation_for(atom_id),
    )
    if contract_error is not None:
        raise _refuse_atom(atom_id, contract_error)
    return neighbor_id


def _check_label_bindings(
    model: MoleculeModel,
    label_bindings: LabelBindings | None,
) -> None:
    if label_bindings is None:
        return
    if not isinstance(label_bindings, Mapping):
        raise CdxmlUnsupportedObjectError(
            "label_bindings",
            "sidecar",
            "label_bindings must be a mapping from atom id to CdxmlLabelBinding",
        )
    for atom_id, binding in label_bindings.items():
        if type(atom_id) is not int or atom_id not in model.atoms:
            raise _refuse_atom(
                atom_id,
                "label binding refers to an atom that is not in the document",
            )
        if not isinstance(binding, CdxmlLabelBinding):
            raise _refuse_atom(atom_id, "label binding must be a CdxmlLabelBinding")
        _check_binding_fields(atom_id, binding)


def _native_label_bindings(
    context: SceneRenderContext,
    atom_ids: set[int],
    bindings: LabelBindings | None,
) -> LabelBindings | None:
    """Detached render contexts without native provenance still require bindings."""
    metadata = getattr(context.state, "document_metadata_state", None)
    source = metadata.cdxml_source if metadata is not None else None
    if not source:
        return bindings
    candidates = {
        i: atom.element
        for i, atom in context.model.atoms.items()
        if i in atom_ids
        and atom.element in AMBIGUOUS_ELEMENT_LABELS
        and str(i) in source["atoms"]
    }
    if not candidates:
        return bindings
    baseline = source["baseline"]["model"]["atoms"]
    nodes = {n.get("id"): n for n in parse_native_xml(source["xml"]).iter("n")}
    resolved = dict(bindings or {})
    for i, symbol in candidates.items():
        old = baseline.get(i, baseline.get(str(i)))
        if not old or old["element"] != symbol:
            continue
        node = nodes[source["atoms"][str(i)]]
        try:
            number = explicit_ambiguous_number(node, symbol)
        except ValueError as exc:
            raise _refuse_atom(i, str(exc)) from exc
        if number is not None:
            identity = CdxmlLabelBinding.element_identity(symbol)
            if resolved.setdefault(i, identity) != identity:
                raise _refuse_atom(i, "label binding conflicts with native element")
    return resolved


def _export_label_plans(
    context: SceneRenderContext,
    atom_ids_in_export: set[int],
    label_bindings: LabelBindings | None,
) -> Iterator[tuple[int, _LabelPlan]]:
    """Validate direct bindings and resolve label plans for exported atoms."""
    model = context.model
    _check_label_bindings(model, label_bindings)
    label_bindings = _native_label_bindings(context, atom_ids_in_export, label_bindings)
    for atom_id in model.atoms:
        if atom_id in atom_ids_in_export:
            yield atom_id, _resolve_label_plan(model, atom_id, label_bindings)


def _check_atom_label_glyphs(
    context: SceneRenderContext,
    atom_id: int,
    label: str,
) -> None:
    from PyQt6.QtGui import QFontInfo

    atom_font = context.renderer.atom_font()
    _check_glyph_font_consistency(
        atom_font, QFontInfo(atom_font).family(), label, "atom", str(atom_id)
    )


def _check_atom_annotation(
    atom_id: int,
    annotation: dict[str, int] | None,
) -> None:
    if not annotation:
        return
    radical = annotation.get("radical_electrons", 0)
    if radical != 0:
        raise CdxmlUnsupportedObjectError(
            "atom",
            str(atom_id),
            f"radical_electrons={radical} has no proved CDXML radical mapping",
        )


def _check_atoms(
    context: SceneRenderContext,
    model: MoleculeModel,
    atom_ids_in_export: set[int],
    label_bindings: LabelBindings | None,
) -> None:
    """Preflight every exported atom's label meaning, annotation and glyphs."""
    for atom_id, label_plan in _export_label_plans(
        context, atom_ids_in_export, label_bindings
    ):
        annotation = model.atom_annotation_for(atom_id)
        _check_atom_annotation(atom_id, annotation)
        if label_plan.check_glyphs:
            _check_atom_label_glyphs(context, atom_id, model.atoms[atom_id].element)


def _check_transform_no_rotation(
    transform: QTransform,
    object_kind: str,
    object_id: str,
) -> None:
    m11 = transform.m11()
    m12 = transform.m12()
    m21 = transform.m21()
    m22 = transform.m22()
    if not math.isclose(m12, 0.0, abs_tol=1e-6):
        raise CdxmlUnsupportedObjectError(
            object_kind,
            object_id,
            "rotated transform (m12 != 0) has no proved RotationAngle encoding",
        )
    if not math.isclose(m21, 0.0, abs_tol=1e-6):
        raise CdxmlUnsupportedObjectError(
            object_kind,
            object_id,
            "rotated transform (m21 != 0) has no proved RotationAngle encoding",
        )
    if not (m11 > 0 and math.isclose(m11, m22, rel_tol=1e-6)):
        raise CdxmlUnsupportedObjectError(
            object_kind,
            object_id,
            "non-uniform or negative scale transform is not supported",
        )


# ── Role preflight ───────────────────────────────────────────────────


def _ring_fill_paints(item: QGraphicsItem) -> bool:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QAbstractGraphicsShapeItem

    if not isinstance(item, QAbstractGraphicsShapeItem):
        return True
    if item.effectiveOpacity() <= 0.0:
        return False
    pen, brush = item.pen(), item.brush()
    has_stroke = pen.style() != Qt.PenStyle.NoPen and pen.color().alpha() > 0
    has_fill = brush.style() != Qt.BrushStyle.NoBrush and brush.color().alpha() > 0
    return has_stroke or has_fill


def _mark_ink(item: QGraphicsItem) -> QPainterPath:
    """The empty corners of a plus can straddle its atom's label box."""
    from PyQt6.QtWidgets import QGraphicsTextItem

    from chemvas.ui.canvas.graphics_items import note_paint_scene_path

    # Mark type and glyph were checked by _validated_attached_marks.
    assert isinstance(item, QGraphicsTextItem)
    return note_paint_scene_path(item)


def _painted_bounds(item: QGraphicsItem) -> QRectF:
    from PyQt6.QtGui import QPainterPath, QPainterPathStroker
    from PyQt6.QtWidgets import QGraphicsLineItem, QGraphicsTextItem

    if isinstance(item, QGraphicsTextItem):
        return _text_ink_bounds(item)
    if isinstance(item, QGraphicsLineItem):
        path = QPainterPath()
        path.moveTo(item.line().p1())
        path.lineTo(item.line().p2())
        stroker = QPainterPathStroker()
        stroker.setWidth(item.pen().widthF())
        stroker.setCapStyle(item.pen().capStyle())
        stroker.setJoinStyle(item.pen().joinStyle())
        return item.sceneTransform().map(stroker.createStroke(path)).boundingRect()
    return item_export_bounds(item)


def _validated_attached_marks(
    context: SceneRenderContext,
    export_items: list[QGraphicsItem],
    chemical_atom_ids: frozenset[int] | set[int],
) -> dict[int, list[QGraphicsTextItem]]:
    from PyQt6.QtWidgets import QGraphicsTextItem

    by_atom: dict[int, list[QGraphicsTextItem]] = {}
    for item in export_items:
        if item.data(0) != "mark" or not item.isVisible():
            continue
        metadata = item.data(1)
        object_id = str(item.data(3) or "?")
        if not isinstance(metadata, dict) or metadata.get("kind") not in (
            "plus",
            "minus",
        ):
            raise CdxmlUnsupportedObjectError(
                "mark",
                object_id,
                "only atom-attached plus/minus text marks have a proved mapping",
            )
        owner = metadata.get("atom_id")
        if type(owner) is not int or owner not in chemical_atom_ids:
            raise CdxmlUnsupportedObjectError(
                "mark",
                object_id,
                "mark owner must be a chemical node in the export set",
            )
        expected = charge_mark_glyph(CHARGE_MARK_TEXT[metadata["kind"]])
        if not isinstance(item, QGraphicsTextItem) or item.toPlainText() != expected:
            raise CdxmlUnsupportedObjectError(
                "mark", object_id, "mark does not paint its recorded plus/minus glyph"
            )
        transform = item.sceneTransform()
        values = (
            transform.m11(),
            transform.m12(),
            transform.m21(),
            transform.m22(),
            transform.dx(),
            transform.dy(),
        )
        if (
            not all(math.isfinite(value) for value in values)
            or _finite_rect(_text_ink_bounds(item)) is None
        ):
            raise CdxmlUnsupportedObjectError(
                "mark", object_id, "mark glyph geometry must be finite"
            )
        _check_note_formatting(context, item, int(item.data(3) or 0))
        by_atom.setdefault(owner, []).append(item)
    return by_atom


def _check_export_arrows(
    context: SceneRenderContext, export_set: set[QGraphicsItem]
) -> set[QGraphicsItem]:
    checked: set[QGraphicsItem] = set()
    for idx, arrow_item in enumerate(context.state.arrow_items()):
        if (
            arrow_item is None
            or arrow_item not in export_set
            or not arrow_item.isVisible()
        ):
            continue
        record = context.arrows.record(arrow_item)
        _check_arrow(record, idx)
        pending = {side for side, text in record.labels if text}
        for child in arrow_item.childItems():
            if child.data(0) != ARROW_LABEL_ROLE or not child.isVisible():
                continue
            side = child.data(1)
            if side not in pending:
                raise CdxmlUnsupportedObjectError(
                    "arrow", str(idx), "unexpected arrow label"
                )
            pending.remove(side)
            _check_note_formatting(context, child, idx)
            checked.add(child)
        if pending:
            raise CdxmlUnsupportedObjectError(
                "arrow", str(idx), "missing visible arrow label"
            )
    return checked


def _preflight_roles(
    export_items: list[QGraphicsItem],
    arrow_labels: set[QGraphicsItem],
) -> None:
    for item in export_items:
        if not item.isVisible():
            continue
        role = item.data(0)
        if role is None or role in EXPORT_EXCLUDED_KINDS:
            continue
        if role == ARROW_LABEL_ROLE:
            if item in arrow_labels:
                continue
            raise CdxmlUnsupportedObjectError(
                "arrow_label",
                str(item.data(3) or "?"),
                "label requires its exported arrow",
            )
        if role == "mark":
            continue  # Validated against its exported owner before role checks.
        if role == "ring":
            # Ring tools record each ring with a transparent fill by default;
            # that record paints nothing and its bonds carry the structure.
            if _ring_fill_paints(item):
                raise CdxmlUnsupportedObjectError(
                    "ring_fill",
                    str(item.data(3) or "?"),
                    "visible ring fills have no proved CDXML mapping",
                )
            continue
        if role in ("atom", "bond", "shape", "note", "note_box", "ts_bracket"):
            continue
        if role in _SUPPORTED_LINE_KINDS or role in _SUPPORTED_ARROW_KINDS:
            continue
        if role == "arrow":
            continue
        if role in ("line", "line_dashed", "line_wavy", "line_bold"):
            if role != "line":
                raise CdxmlUnsupportedObjectError(
                    "line",
                    str(item.data(3) or "?"),
                    f"line kind '{role}' has no proved CDXML mapping",
                )
            continue
        raise CdxmlUnsupportedObjectError(
            str(role),
            str(item.data(1) or item.data(3) or "?"),
            f"object role '{role}' has no proved CDXML mapping",
        )


# ── Fragment interleaving check ─────────────────────────────────────


def _atom_scene_rank_map(
    context: SceneRenderContext, scene_rank: Mapping[int, int]
) -> dict[int, int]:
    atom_rank_map: dict[int, int] = {}
    for item in context.scene.items():
        if item.data(0) == "atom":
            aid = item.data(1)
            if isinstance(aid, int):
                atom_rank_map[aid] = scene_rank.get(id(item), 0)

    return atom_rank_map


def _check_item_fragment_interleave(
    export_items: list[QGraphicsItem],
    frag_ranges: list[tuple[int, int, int]],
    frag_items: dict[int, list[QGraphicsItem]],
    scene_pos: dict[int, int],
    export_set: set[QGraphicsItem],
    bracket_reach: Mapping[int, list[_Rect]],
    frag_anchor_ranks: Mapping[int, int],
    charge_ink: Mapping[QGraphicsItem, QPainterPath],
    painted_bounds: Callable[[QGraphicsItem], QRectF],
    *,
    documentary_caption_aryl_ids: frozenset[int] = frozenset(),
    documentary_bond_ids: frozenset[int] = frozenset(),
) -> None:
    non_frag_roles = frozenset(
        {
            "note",
            "arrow",
            ARROW_LABEL_ROLE,
            "line",
            "line_dashed",
            "shape",
            "ts_bracket",
            "mark",
        }
    )
    for item in export_items:
        role = item.data(0)
        if not item.isVisible():
            continue
        if role == "atom":
            aid = item.data(1)
            if not isinstance(aid, int) or aid not in documentary_caption_aryl_ids:
                continue
            role_key = "aryl_label_caption"
        elif role == "bond" and item.data(1) in documentary_bond_ids:
            role_key = "documentary_contact"
        elif role not in non_frag_roles:
            continue
        else:
            role_key = str(role)
        item_rank = scene_pos.get(id(item), -1)
        mark_ink = charge_ink.get(item)
        if mark_ink is not None:
            item_bounds = mark_ink.boundingRect()
        elif role in {"mark", "note", ARROW_LABEL_ROLE}:
            item_bounds = _text_ink_bounds(item)
        else:
            item_bounds = item.sceneBoundingRect()
        reach = bracket_reach.get(id(item))
        for frag_min, frag_max, comp_idx in frag_ranges:
            if frag_min < item_rank < frag_max:
                for frag_item in frag_items.get(comp_idx, []):
                    if frag_item is item or frag_item not in export_set:
                        continue
                    frag_bounds = (
                        painted_bounds(frag_item)
                        if role in {"mark", "note", ARROW_LABEL_ROLE}
                        or frag_item.data(0) == "mark"
                        or reach is not None
                        else frag_item.sceneBoundingRect()
                    )
                    if _item_touches(item_bounds, reach, frag_bounds) and (
                        mark_ink is None or mark_ink.intersects(frag_bounds)
                    ):
                        if reach is not None and (
                            scene_pos.get(id(frag_item), -1) < item_rank
                        ) == (frag_anchor_ranks[comp_idx] < item_rank):
                            # The contacting ink retains its side of the bracket
                            # when the fragment is placed at its top atom rank.
                            continue
                        raise CdxmlUnsupportedObjectError(
                            role_key,
                            str(item.data(3) or item.data(1) or "?"),
                            "item interleaves with a fragment's z-order "
                            "(between its bonds and atoms); CDXML cannot "
                            "represent this stacking",
                        )


def _check_fragment_pair_interleave(
    frag_ranges: list[tuple[int, int, int]],
    frag_items: dict[int, list[QGraphicsItem]],
    painted_bounds: Callable[[QGraphicsItem], QRectF],
) -> None:
    # Reuse each component's list across overlapping rank ranges.
    measured: dict[int, list[QRectF]] = {}

    def bounds(component: int) -> list[QRectF]:
        if component not in measured:
            measured[component] = [
                painted_bounds(item) for item in frag_items.get(component, [])
            ]
        return measured[component]

    for i, (min_i, max_i, comp_i) in enumerate(frag_ranges):
        for min_j, max_j, comp_j in frag_ranges[i + 1 :]:
            if min_i < max_j and min_j < max_i:
                for bi in bounds(comp_i):
                    for bj in bounds(comp_j):
                        if bi.intersects(bj):
                            raise CdxmlUnsupportedObjectError(
                                "fragment",
                                str(comp_i),
                                "two fragments interleave in z-order and "
                                "overlap spatially; CDXML cannot represent "
                                "this stacking",
                            )


def _check_fragment_interleaving(
    context: SceneRenderContext,
    export_items: list[QGraphicsItem],
    atom_ids_in_export: set[int],
    *,
    documentary_bond_ids: frozenset[int] = frozenset(),
    documentary_caption_aryl_ids: frozenset[int] = frozenset(),
) -> None:
    from PyQt6.QtCore import Qt as QtCore_Qt

    model = context.model
    bond_pairs = _bond_pairs_for_export(model, atom_ids_in_export, documentary_bond_ids)
    components = connected_atom_components(atom_ids_in_export, bond_pairs)
    atom_to_comp: dict[int, int] = {}
    for comp_idx, comp in enumerate(components):
        for aid in comp:
            atom_to_comp[aid] = comp_idx

    frag_items: dict[int, list[QGraphicsItem]] = {}
    for item in context.scene.items():
        role = item.data(0)
        if role == "atom":
            aid = item.data(1)
            if isinstance(aid, int) and aid in atom_to_comp:
                frag_items.setdefault(atom_to_comp[aid], []).append(item)
        elif role == "bond":
            bid = item.data(1)
            if isinstance(bid, int) and bid in documentary_bond_ids:
                continue
            if isinstance(bid, int) and 0 <= bid < len(model.bonds):
                bond = model.bonds[bid]
                if bond is not None and bond.a in atom_to_comp:
                    frag_items.setdefault(atom_to_comp[bond.a], []).append(item)

    # Attach every mark before checking any of them against its siblings.
    attached_marks: list[tuple[QGraphicsItem, int, int, int]] = []
    for item in export_items:
        if item.data(0) != "mark" or not item.isVisible():
            continue
        metadata = item.data(1)
        owner = metadata.get("atom_id")
        mark_comp_idx = atom_to_comp.get(owner)
        if mark_comp_idx is not None:
            frag_items.setdefault(mark_comp_idx, []).append(item)
            sign = 1 if metadata["kind"] == "plus" else -1
            attached_marks.append((item, owner, mark_comp_idx, sign))

    if not frag_items:
        return

    # Reuse painted bounds only within this read of the scene.
    painted_bounds = cache(_painted_bounds)
    export_set = set(export_items)
    charge_ink: dict[QGraphicsItem, QPainterPath] = {}
    # A child objecttag paints with its node in the consumer. Its source rank
    # cannot be retained independently: refuse any overlapping fragment ink,
    # including when the source mark lies outside the fragment's rank range.
    for item, owner, mark_comp_idx, sign in attached_marks:
        # Only a matching formal charge has a defined charged atom wrapper.
        # Keep the conservative box guard for independent drawing marks.
        annotation = model.atom_annotation_for(owner)
        ink: QRectF | QPainterPath
        if annotation and annotation.get("formal_charge") == sign:
            charge_ink[item] = _mark_ink(item)
            ink = charge_ink[item]
        else:
            ink = _text_ink_bounds(item)
        for fragment_item in frag_items.get(mark_comp_idx, []):
            if (
                fragment_item is not item
                and fragment_item in export_set
                and ink.intersects(painted_bounds(fragment_item))
            ):
                raise CdxmlUnsupportedObjectError(
                    "mark",
                    str(item.data(3) or "?"),
                    "mark ink interleaves with fragment paint; child objecttag has no independently proved paint order",
                )

    scene_order = list(context.scene.items(QtCore_Qt.SortOrder.AscendingOrder))
    scene_pos = {id(it): i for i, it in enumerate(scene_order)}

    frag_ranges: list[tuple[int, int, int]] = []
    for comp_idx, items_list in frag_items.items():
        ranks = [scene_pos.get(id(it), 0) for it in items_list]
        if ranks:
            frag_ranges.append((min(ranks), max(ranks), comp_idx))

    atom_ranks = _atom_scene_rank_map(context, scene_pos)
    frag_anchor_ranks = {
        index: max(atom_ranks.get(aid, 0) for aid in component)
        for index, component in enumerate(components)
    }
    _check_item_fragment_interleave(
        export_items,
        frag_ranges,
        frag_items,
        scene_pos,
        export_set,
        _ts_bracket_reach(context, export_items),
        frag_anchor_ranks,
        charge_ink,
        painted_bounds,
        documentary_bond_ids=documentary_bond_ids,
        documentary_caption_aryl_ids=documentary_caption_aryl_ids,
    )
    _check_fragment_pair_interleave(frag_ranges, frag_items, painted_bounds)


def _chemvas_objecttag_name(suffix: str) -> str:
    if suffix.startswith(_CHEMVAS_OBJECTTAG_PREFIX):
        return suffix
    return f"{_CHEMVAS_OBJECTTAG_PREFIX}{suffix}"


def _add_chemvas_string_objecttag(
    parent: ET.Element,
    name: str,
    value: str,
) -> None:
    tag = ET.SubElement(parent, "objecttag")
    tag.set("Name", _chemvas_objecttag_name(name))
    tag.set("TagType", "String")
    tag.set("Persistent", "yes")
    tag.set("Tracking", "no")
    tag.set("Value", _validate_xml_text(value, "objecttag", name))


def _documentary_contact_value(contact: CdxmlDocumentaryContact) -> str:
    lines = [
        f"classification={contact.classification}",
        f"bond_id={contact.bond_id}",
        f"a={contact.a}",
        f"b={contact.b}",
        f"native_order={contact.native_order}",
        f"native_style={contact.native_style}",
        "chemical_meaning=unspecified",
    ]
    if contact.contact_id is not None:
        lines.append(f"contact_id={contact.contact_id}")
    return "\n".join(lines)


def _aryl_label_atom_ids(label_bindings: LabelBindings | None) -> set[int]:
    if not label_bindings:
        return set()
    return {
        atom_id
        for atom_id, binding in label_bindings.items()
        if binding.meaning == "aryl_label"
    }


def _documentary_caption_atom_ids(
    label_bindings: LabelBindings | None,
    atom_ids_in_export: set[int],
) -> frozenset[int]:
    if not label_bindings:
        return frozenset()
    return frozenset(
        atom_id
        for atom_id in _aryl_label_atom_ids(label_bindings)
        if atom_id in atom_ids_in_export
    )


def _check_documentary_aryl_caption_chemical_degree(
    model: MoleculeModel,
    caption_aryl_ids: frozenset[int],
    documentary_bond_ids: frozenset[int],
) -> None:
    for aryl_id in caption_aryl_ids:
        for bond_id, bond in enumerate(model.bonds):
            if bond is None:
                continue
            if bond_id in documentary_bond_ids:
                continue
            if aryl_id not in (bond.a, bond.b):
                continue
            raise CdxmlUnsupportedObjectError(
                "atom",
                str(aryl_id),
                "aryl_label export refuses any non-documentary bond on Ar; "
                "page captions cannot retain native <b> encoding or omit "
                "bonds that still exist in the document",
            )


@dataclass(frozen=True)
class _CdxmlCaptionExportLayout:
    caption_aryl_ids: frozenset[int]
    chemical_atom_ids: set[int]
    documentary_bond_ids: frozenset[int]
    authorized_contacts: tuple[CdxmlDocumentaryContact, ...]
    components: tuple[tuple[int, ...], ...]


def _cdxml_caption_export_layout(
    model: MoleculeModel,
    atom_ids_in_export: set[int],
    label_bindings: LabelBindings | None,
    documentary_contacts: DocumentaryContacts | None,
) -> _CdxmlCaptionExportLayout:
    documentary_bond_ids, authorized_contacts = _validated_documentary_plan(
        model,
        atom_ids_in_export,
        label_bindings,
        documentary_contacts,
    )
    caption_aryl_ids = _documentary_caption_atom_ids(
        label_bindings,
        atom_ids_in_export,
    )
    _check_documentary_aryl_caption_chemical_degree(
        model,
        caption_aryl_ids,
        documentary_bond_ids,
    )
    chemical_atom_ids = atom_ids_in_export - set(caption_aryl_ids)
    bond_pairs = _bond_pairs_for_export(
        model,
        chemical_atom_ids,
        documentary_bond_ids,
    )
    components = connected_atom_components(chemical_atom_ids, bond_pairs)
    return _CdxmlCaptionExportLayout(
        caption_aryl_ids=caption_aryl_ids,
        chemical_atom_ids=chemical_atom_ids,
        documentary_bond_ids=documentary_bond_ids,
        authorized_contacts=authorized_contacts,
        components=components,
    )


def _collect_aryl_label_caption_z_elements(
    context: SceneRenderContext,
    caption_aryl_ids: frozenset[int],
    label_plans: Mapping[int, _LabelPlan],
    scene_rank: dict[int, int],
    ids: _IdAllocator,
    fonts: _FontTable,
    colors: _ColorTable,
    scale: float,
    ox: float,
    oy: float,
) -> list[tuple[int, ET.Element]]:
    z_elements: list[tuple[int, ET.Element]] = []
    for atom_id in sorted(caption_aryl_ids):
        note = label_plans[atom_id].documentary_aryl_note
        if note is None:
            continue
        caption_el = _emit_documentary_aryl_caption(
            context,
            atom_id,
            note,
            ids,
            fonts,
            colors,
            scale,
            ox,
            oy,
        )
        atom_item = context.state.atom_graphics_state.atom_items.get(atom_id)
        caption_rank = scene_rank.get(id(atom_item), 0) if atom_item is not None else 0
        z_elements.append((caption_rank, caption_el))
    return z_elements


def _collect_documentary_contact_z_elements(
    context: SceneRenderContext,
    model: MoleculeModel,
    documentary_bond_ids: frozenset[int],
    contact_by_bond: Mapping[int, CdxmlDocumentaryContact],
    scene_rank: dict[int, int],
    ids: _IdAllocator,
    colors: _ColorTable,
    scale: float,
    ox: float,
    oy: float,
    line_width_scaled: float,
    bond_color_hex: str,
) -> list[tuple[int, ET.Element]]:
    z_elements: list[tuple[int, ET.Element]] = []
    for bond_id in sorted(documentary_bond_ids):
        bond = model.bonds[bond_id]
        assert bond is not None
        contact = contact_by_bond[bond_id]
        graphic = _emit_documentary_contact_line(
            model,
            bond,
            contact,
            ids,
            colors,
            scale,
            ox,
            oy,
            line_width_scaled,
            bond_color_hex,
        )
        z_elements.append((_bond_scene_rank(context, bond_id, scene_rank), graphic))
    return z_elements


def _documentary_aryl_caption_metadata(atom_id: int) -> str:
    return "\n".join(
        [
            f"atom_id={atom_id}",
            "expected_label=Ar",
            "meaning=aryl_label",
            "unexpanded_aryl_label=yes",
            "chemical_atom_identity=none",
            "automatic_tracking=no",
        ]
    )


def _validated_documentary_plan(
    model: MoleculeModel,
    atom_ids_in_export: set[int],
    label_bindings: LabelBindings | None,
    documentary_contacts: DocumentaryContacts | None,
) -> tuple[frozenset[int], tuple[CdxmlDocumentaryContact, ...]]:
    if not documentary_contacts:
        return frozenset(), ()
    if type(documentary_contacts) not in (tuple, list):
        raise CdxmlUnsupportedObjectError(
            "documentary_contacts",
            "sidecar",
            "documentary_contacts must be a sequence of contact records",
        )
    aryl_ids = _aryl_label_atom_ids(label_bindings)
    if not aryl_ids:
        raise CdxmlUnsupportedObjectError(
            "documentary_contacts",
            "sidecar",
            "documentary_contacts require at least one aryl_label binding on Ar",
        )
    permitted: set[int] = set()
    authorized: list[CdxmlDocumentaryContact] = []
    for index, contact in enumerate(documentary_contacts):
        where = f"documentary_contacts[{index}]"
        try:
            contact = authorize_documentary_contact_for_export(contact, where=where)
        except ValueError as exc:
            raise CdxmlUnsupportedObjectError(
                "documentary_contacts",
                str(index),
                str(exc),
            ) from exc
        if contact.contact_id is not None:
            _validate_xml_text(
                contact.contact_id, "documentary_contact", str(contact.bond_id)
            )
        bond = model.bond_for_id(contact.bond_id)
        if bond is None:
            raise CdxmlUnsupportedObjectError(
                "documentary_contacts",
                str(contact.bond_id),
                f"bond_id {contact.bond_id} does not match a bond in the document",
            )
        if (bond.a, bond.b) != (contact.a, contact.b):
            raise CdxmlUnsupportedObjectError(
                "documentary_contacts",
                str(contact.bond_id),
                "documentary contact endpoints do not match the document bond",
            )
        if bond.order != contact.native_order or bond.style != contact.native_style:
            raise CdxmlUnsupportedObjectError(
                "bond",
                str(contact.bond_id),
                "documentary contact native_order or native_style does not match "
                "the document bond",
            )
        if bond.order != 1 or bond.style != "dotted":
            raise CdxmlUnsupportedObjectError(
                "bond",
                str(contact.bond_id),
                "documentary contact permission applies only to native order-1 "
                "dotted bonds",
            )
        if bond.a not in atom_ids_in_export or bond.b not in atom_ids_in_export:
            raise CdxmlUnsupportedObjectError(
                "documentary_contacts",
                str(contact.bond_id),
                "documentary contact bond endpoints are hidden or outside the "
                "export scope",
            )
        _bond_axis(model, bond, contact.bond_id)
        if contact.a in aryl_ids and contact.b in aryl_ids:
            raise CdxmlUnsupportedObjectError(
                "documentary_contacts",
                str(contact.bond_id),
                "documentary contact must name exactly one aryl_label Ar endpoint",
            )
        if contact.a in aryl_ids:
            partner_id = contact.b
        elif contact.b in aryl_ids:
            partner_id = contact.a
        else:
            raise CdxmlUnsupportedObjectError(
                "documentary_contacts",
                str(contact.bond_id),
                "documentary contact must name exactly one aryl_label Ar endpoint",
            )
        partner_plan = _resolve_label_plan(model, partner_id, label_bindings)
        if partner_plan.atomic_number is None:
            raise CdxmlUnsupportedObjectError(
                "documentary_contacts",
                str(contact.bond_id),
                "the non-aryl documentary contact endpoint must export as a "
                "supported elemental identity",
            )
        permitted.add(contact.bond_id)
        authorized.append(contact)

    if len({contact.bond_id for contact in authorized}) != len(authorized):
        raise CdxmlUnsupportedObjectError(
            "documentary_contacts",
            "sidecar",
            "documentary_contacts repeats a bond_id",
        )

    return frozenset(permitted), tuple(authorized)


def _bond_pairs_for_export(
    model: MoleculeModel,
    atom_ids_in_export: set[int],
    documentary_bond_ids: frozenset[int],
) -> list[tuple[int, int]]:
    bond_pairs: list[tuple[int, int]] = []
    for bond_id, bond in enumerate(model.bonds):
        if bond is None:
            continue
        if bond_id in documentary_bond_ids:
            continue
        if bond.a in atom_ids_in_export and bond.b in atom_ids_in_export:
            bond_pairs.append((bond.a, bond.b))
    return bond_pairs


def _bond_scene_rank(
    context: SceneRenderContext,
    bond_id: int,
    scene_rank: dict[int, int],
) -> int:
    ranks = [
        scene_rank.get(id(item), 0)
        for item in context.state.bond_graphics_state.bond_items.get(bond_id) or []
    ]
    if ranks:
        return max(ranks)
    bond = context.model.bonds[bond_id]
    assert bond is not None
    atom_ranks = []
    for atom_id in (bond.a, bond.b):
        for item in context.scene.items():
            if item.data(0) == "atom" and item.data(1) == atom_id:
                atom_ranks.append(scene_rank.get(id(item), 0))
    return max(atom_ranks) if atom_ranks else 0


def _emit_documentary_contact_line(
    model: MoleculeModel,
    bond: Bond,
    contact: CdxmlDocumentaryContact,
    ids: _IdAllocator,
    colors: _ColorTable,
    s: float,
    ox: float,
    oy: float,
    line_width_scaled: float,
    bond_color_hex: str,
) -> ET.Element:
    ax = _scale_coord(model.atoms[bond.a].x, ox, s)
    ay = _scale_coord(model.atoms[bond.a].y, oy, s)
    bx = _scale_coord(model.atoms[bond.b].x, ox, s)
    by = _scale_coord(model.atoms[bond.b].y, oy, s)
    g = _line_element(ids, ax, ay, bx, by, line_width_scaled, "Dashed")
    effective_color = bond.color if bond.color != "#000000" else bond_color_hex
    if effective_color != "#000000":
        g.set("color", str(colors.reference(effective_color)))
    _add_chemvas_string_objecttag(
        g,
        "DocumentaryContact",
        _documentary_contact_value(contact),
    )
    return g


# ── Main preflight ───────────────────────────────────────────────────


def _check_background(background: str) -> None:
    if background not in ("white", "transparent"):
        raise CdxmlUnsupportedObjectError(
            "background",
            background,
            "only 'white' and 'transparent' backgrounds are supported",
        )


def preflight_cdxml(
    context: SceneRenderContext,
    items: Sequence[QGraphicsItem],
    plan: ExportPlan,
    *,
    background: str = "white",
    groups: Mapping[int, SceneGroup] | None = None,
    label_bindings: LabelBindings | None = None,
    documentary_contacts: DocumentaryContacts | None = None,
) -> None:
    """Validate every visible item can be faithfully serialized.

    Raises CdxmlUnsupportedObjectError for the first unsupported construct.
    Must be called before any file I/O.
    """
    _check_background(background)

    _check_perspective_inactive(context)

    model = context.model
    export_items = export_item_closure(list(items))
    export_set = set(export_items)

    atom_ids_in_export = visible_atom_ids(export_items)
    exported_record_ids: set[int] = set()
    if groups:
        for item in export_items:
            if item.data(0) == "atom" and not item.isVisible():
                continue
            rec_id = item.data(3)
            if isinstance(rec_id, int):
                exported_record_ids.add(rec_id)

    bond_color = context.renderer.bond_pen().color().name()

    _check_atoms(context, model, atom_ids_in_export, label_bindings)
    export_layout = _cdxml_caption_export_layout(
        model,
        atom_ids_in_export,
        label_bindings,
        documentary_contacts,
    )
    documentary_bond_ids = export_layout.documentary_bond_ids
    _validated_attached_marks(context, export_items, export_layout.chemical_atom_ids)
    chemical_atom_ids = export_layout.chemical_atom_ids
    caption_aryl_ids = export_layout.caption_aryl_ids

    for bond_id, bond in enumerate(model.bonds):
        if bond is None:
            continue
        if bond_id in documentary_bond_ids:
            continue
        if bond.a not in atom_ids_in_export and bond.b not in atom_ids_in_export:
            continue
        if bond.a in atom_ids_in_export and bond.b in atom_ids_in_export:
            _resolved_bond_encoding(context, bond, bond_id)
        else:
            raise CdxmlUnsupportedObjectError(
                "bond",
                str(bond_id),
                "selection cuts through a bond; export the whole molecule or "
                "deselect atoms on both sides",
            )

    for item in export_items:
        role = item.data(0)
        if role == "bond":
            bond_id_val = item.data(1)
            if isinstance(bond_id_val, int) and 0 <= bond_id_val < len(model.bonds):
                bond = model.bonds[bond_id_val]
                if bond is not None:
                    if (
                        bond.a not in atom_ids_in_export
                        or bond.b not in atom_ids_in_export
                    ):
                        raise CdxmlUnsupportedObjectError(
                            "bond",
                            str(bond_id_val),
                            "bond endpoint atoms are not in the export set; "
                            "include both endpoint atoms or remove the bond",
                        )

    arrow_labels = _check_export_arrows(context, export_set)

    for idx, rec_id in enumerate(context.state.shape_state.order):
        rec = context.state.shape_state.records.get(rec_id)
        shape_item = context.state.scene_items_state.shape_items.get(rec_id)
        if rec is not None and shape_item is not None and shape_item in export_set:
            _check_shape(rec, idx, stroke_color=bond_color)

    for idx, note_item in enumerate(context.state.note_items()):
        if note_item is not None and note_item in export_set:
            _check_note_formatting(context, note_item, idx)
            _check_note_box(context, note_item, idx)

    _check_ts_brackets(context, export_items, export_set)

    _preflight_roles(export_items, arrow_labels)

    _check_fragment_interleaving(
        context,
        export_items,
        chemical_atom_ids,
        documentary_bond_ids=documentary_bond_ids,
        documentary_caption_aryl_ids=caption_aryl_ids,
    )

    if groups:
        for group_id, group in groups.items():
            if group.atom_ids & atom_ids_in_export:
                raise CdxmlUnsupportedObjectError(
                    "group",
                    str(group_id),
                    "group emission is not yet implemented in CDXML export",
                )
            if group.item_ids and set(group.item_ids) & exported_record_ids:
                raise CdxmlUnsupportedObjectError(
                    "group",
                    str(group_id),
                    "group with item members is not yet implemented in CDXML export",
                )


# ── Z order ───────────────────────────────────────────────────────────
# ZOrder.htm: CDXML ``Z`` (INT16, back-to-front) is a property of Node, Bond,
# Text, Graphic, Curve, EmbeddedObject, Table, NamedAlternativeGroup,
# Spectrum, TLCPlate and Arrow. A missing Z counts as 0 and objects sharing 0
# are arranged among themselves randomly. Group, Fragment and Page do not
# list it. Of the elements written here, every ``n``, ``b``, ``t`` and
# ``graphic`` therefore gets its own explicit positive Z and no container
# gets one. Page objects keep their scene-rank order (a molecule stays one
# fragment at its top atom rank, guarded by the interleave checks) and each
# takes one contiguous Z block; inside a fragment the atoms and bonds follow
# their own scene paint order, a node before its contracted group and label.

_Z_TAGS = frozenset({"n", "b", "t", "graphic", "arrow"})
_Z_MAX = 32767  # INT16


def _fragment_item_ranks(
    context: SceneRenderContext, scene_rank: dict[int, int]
) -> dict[tuple[str, int], list[int]]:
    ranks: dict[tuple[str, int], list[int]] = {}
    for item in context.scene.items():
        role = item.data(0)
        key = item.data(1)
        if role in ("atom", "bond") and isinstance(key, int):
            ranks.setdefault((role, key), []).append(scene_rank.get(id(item), 0))
    return ranks


def _paint_range(
    item_ranks: dict[tuple[str, int], list[int]], role: str, object_id: int
) -> tuple[int, int]:
    ranks = item_ranks.get((role, object_id))
    if not ranks:
        raise CdxmlUnsupportedObjectError(
            role,
            str(object_id),
            "no scene item paints this object, so its z-order cannot be fixed",
        )
    return min(ranks), max(ranks)


def _fragment_z_leaves(
    frag: ET.Element, paint_ranges: dict[int, tuple[int, int]]
) -> list[ET.Element]:
    children = list(frag)
    order = sorted(
        range(len(children)),
        key=lambda index: (*paint_ranges[id(children[index])], index),
    )
    top = -1
    leaves: list[ET.Element] = []
    for index in order:
        child = children[index]
        low, high = paint_ranges[id(child)]
        if low < top:
            raise CdxmlUnsupportedObjectError(
                "fragment",
                str(frag.get("id")),
                "an atom or bond's scene items are split by another atom or "
                "bond in z-order; one CDXML object has one Z",
            )
        top = max(top, high)
        leaves.extend(el for el in child.iter() if el.tag in _Z_TAGS)
    return leaves


def _assign_z(
    page_objects: Sequence[ET.Element], paint_ranges: dict[int, tuple[int, int]]
) -> None:
    leaves: list[ET.Element] = []
    for el in page_objects:
        if el.tag == "fragment":
            leaves.extend(_fragment_z_leaves(el, paint_ranges))
        else:
            leaves.extend(d for d in el.iter() if d.tag in _Z_TAGS)
    if len(leaves) > _Z_MAX:
        raise CdxmlUnsupportedObjectError(
            "page",
            "1",
            f"{len(leaves)} drawable objects need Z values above the INT16 "
            f"limit {_Z_MAX}; CDXML cannot order them",
        )
    for z, leaf in enumerate(leaves, start=1):
        leaf.set("Z", str(z))


# ── Fragment serialization ───────────────────────────────────────────


def _serialize_fragments(
    components: Sequence[Sequence[int]],
    model: MoleculeModel,
    ids: _IdAllocator,
    colors: _ColorTable,
    fonts: _FontTable,
    s: float,
    ox: float,
    oy: float,
    context: SceneRenderContext,
    scene_rank: dict[int, int],
    label_plans: Mapping[int, _LabelPlan],
    paint_ranges: dict[int, tuple[int, int]] | None = None,
    documentary_bond_ids: frozenset[int] = frozenset(),
    documentary_caption_aryl_ids: frozenset[int] = frozenset(),
    attached_marks: Mapping[int, list[QGraphicsTextItem]] | None = None,
) -> list[tuple[int, ET.Element]]:
    atom_cdxml_ids: dict[int, int] = {}
    item_ranks = _fragment_item_ranks(context, scene_rank)
    if paint_ranges is None:
        paint_ranges = {}

    atom_rank_map = _atom_scene_rank_map(context, scene_rank)

    result: list[tuple[int, ET.Element]] = []

    for component in components:
        frag_cdxml_id = ids.next()
        frag = ET.Element("fragment")
        frag.set("id", str(frag_cdxml_id))

        frag_rank = max(atom_rank_map.get(aid, 0) for aid in component)

        for atom_id in sorted(component):
            if atom_id in documentary_caption_aryl_ids:
                continue
            atom = model.atoms[atom_id]
            node_id = ids.next()
            atom_cdxml_ids[atom_id] = node_id

            ax = _scale_coord(atom.x, ox, s)
            ay = _scale_coord(atom.y, oy, s)

            n = ET.SubElement(frag, "n")
            n.set("id", str(node_id))
            n.set("p", _pt_attr(ax, ay))
            paint_ranges[id(n)] = _paint_range(item_ranks, "atom", atom_id)

            label_plan = label_plans[atom_id]
            z = label_plan.atomic_number
            if z is None:
                n.set(
                    "NodeType",
                    "Nickname",
                )
            elif z != 6 or label_plan.isotope is not None:
                n.set("Element", str(z))
            if label_plan.isotope is not None:
                n.set("Isotope", str(label_plan.isotope[1]))

            annotation = model.atom_annotation_for(atom_id)
            charge = 0
            if annotation:
                charge = annotation.get("formal_charge", 0)
            if charge != 0:
                n.set("Charge", str(charge))

            if atom.color != "#000000":
                n.set("color", str(colors.reference(atom.color)))

            if label_plan.fragment is not None and label_plan.neighbor_id is not None:
                neighbor = model.atoms[label_plan.neighbor_id]
                _add_nickname_fragment(
                    n,
                    _nickname_fragment_definition(label_plan.fragment),
                    (ax, ay),
                    (_scale_coord(neighbor.x, ox, s), _scale_coord(neighbor.y, oy, s)),
                    ids,
                )

            show_label = z is None or atom.element != "C" or atom.explicit_label
            if show_label:
                _add_atom_label(
                    n,
                    ids,
                    fonts,
                    colors,
                    s,
                    ox,
                    oy,
                    context,
                    atom_id,
                    isotope=label_plan.isotope,
                    # Native save/reopen proves these exact labels retain their
                    # typed graph. Identifier H labels and bound Ar fragments
                    # must not be interpreted from their visible spelling.
                    interpret_chemically=(
                        label_plan.generic_nickname is not None
                        or (
                            atom.element in {"P", "O", "H"}
                            and ATOMIC_NUMBERS[atom.element] == z
                        )
                        or (
                            atom.element in {"Me", "tBu"}
                            and label_plan.fragment == atom.element
                        )
                    ),
                )
                if label_plan.generic_nickname is not None:
                    neighbor_point = None
                    if label_plan.neighbor_id is not None:
                        neighbor = model.atoms[label_plan.neighbor_id]
                        neighbor_point = (
                            _scale_coord(neighbor.x, ox, s),
                            _scale_coord(neighbor.y, oy, s),
                        )
                    _add_generic_aryl_fragment(n, neighbor_point, ids)

            for mark_item in (attached_marks or {}).get(atom_id, []):
                texts = _emit_note(mark_item, context, ids, fonts, colors, s, ox, oy)
                for text in texts:
                    baseline_x, baseline_y = map(float, text.attrib["p"].split())
                    tag = ET.SubElement(
                        n,
                        "objecttag",
                        id=str(ids.next()),
                        Name="chemvasMark",
                        TagType="String",
                        Persistent="yes",
                        Value=mark_item.toPlainText(),
                        PositioningType="offset",
                        PositioningOffset=_pt_attr(baseline_x - ax, baseline_y - ay),
                    )
                    tag.append(text)

        component_ids = set(component)
        for bond_id, bond in enumerate(model.bonds):
            if bond is None:
                continue
            if bond_id in documentary_bond_ids:
                continue
            if bond.a not in component_ids or bond.b not in component_ids:
                continue
            display, position = _resolved_bond_encoding(context, bond, bond_id)
            b_el = ET.SubElement(frag, "b")
            b_el.set("id", str(ids.next()))
            paint_ranges[id(b_el)] = _paint_range(item_ranks, "bond", bond_id)
            b_el.set("B", str(atom_cdxml_ids[bond.a]))
            b_el.set("E", str(atom_cdxml_ids[bond.b]))

            if bond.order != 1 or bond.style in {
                "dotted",
                "wavy",
                "bold_in",
                "bold_out",
            }:
                b_el.set("Order", str(bond.order))

            if display is not None:
                b_el.set("Display", display)
            if bond.style in {"bold_in", "bold_out"}:
                # The Qt strip collapses to a normal stroke at this threshold.
                width = context.renderer.bold_bond_width()
                base_width = context.renderer.bond_line_width()
                if width <= base_width + 1e-6:
                    width = base_width
                b_el.set("BoldWidth", f"{width * s:.12g}")

            if position is not None:
                b_el.set("DoublePosition", position)
                # Native saved-SVG controls use the actual B-E length for this
                # bond-local percentage, even with a different root BondLength.
                # Bind it to the same two scene centerlines used on screen.
                items = context.state.bond_graphics_state.bond_items[bond_id]
                axis = _bond_axis(model, bond, bond_id)
                offsets = []
                for item in items:
                    x1, y1, x2, y2 = _scene_line(item)
                    offsets.append(_axis_coords(axis, (x1 + x2) / 2, (y1 + y2) / 2)[1])
                a, b = model.atoms[bond.a], model.atoms[bond.b]
                distance = math.hypot(b.x - a.x, b.y - a.y)
                b_el.set(
                    "BondSpacing",
                    f"{abs(offsets[1] - offsets[0]) / distance * 100:.12g}",
                )

            if bond.color != "#000000":
                b_el.set("color", str(colors.reference(bond.color)))

        _add_charged_atom_definitions(frag, ids)
        result.append((frag_rank, frag))

    return result


# ── Main serialization ───────────────────────────────────────────────


def serialize_cdxml(
    context: SceneRenderContext,
    items: Sequence[QGraphicsItem],
    plan: ExportPlan,
    *,
    background: str = "white",
    groups: Mapping[int, SceneGroup] | None = None,
    label_bindings: LabelBindings | None = None,
    documentary_contacts: DocumentaryContacts | None = None,
    layout_reference: CdxmlTextLayoutReference | None = None,
) -> bytes:
    """Serialize the export items to a CDXML byte string.

    The caller must have run preflight_cdxml first.
    """
    _check_background(background)

    from PyQt6.QtCore import Qt as QtCore_Qt

    s = _uniform_scale(plan)
    ox, oy = plan.source_x, plan.source_y

    ids = _IdAllocator()
    colors = _ColorTable()
    fonts = _FontTable()

    model = context.model
    export_items = export_item_closure(list(items))
    export_set = set(export_items)

    scene_rank: dict[int, int] = {}
    for rank, scene_item in enumerate(
        context.scene.items(QtCore_Qt.SortOrder.AscendingOrder)
    ):
        scene_rank[id(scene_item)] = rank

    atom_ids_in_export = visible_atom_ids(export_items)
    label_plans = dict(_export_label_plans(context, atom_ids_in_export, label_bindings))
    export_layout = _cdxml_caption_export_layout(
        model,
        atom_ids_in_export,
        label_bindings,
        documentary_contacts,
    )
    documentary_bond_ids = export_layout.documentary_bond_ids
    attached_marks = _validated_attached_marks(
        context, export_items, export_layout.chemical_atom_ids
    )
    components = export_layout.components
    _check_fragment_interleaving(
        context,
        export_items,
        export_layout.chemical_atom_ids,
        documentary_bond_ids=documentary_bond_ids,
        documentary_caption_aryl_ids=export_layout.caption_aryl_ids,
    )
    contact_by_bond = {
        contact.bond_id: contact for contact in export_layout.authorized_contacts
    }

    renderer = context.renderer
    style = renderer.style
    settings = context.state.tool_settings_state
    line_width_scaled = renderer.bond_line_width() * s
    bold_width_scaled = renderer.bold_bond_width() * s
    hash_spacing_scaled = renderer.hash_spacing() * s
    bond_length_scaled = style.bond_length_px * s
    bond_spacing_scaled = renderer.bond_spacing() * s
    arrow_lw_scaled = settings.arrow_line_width * s
    shape_sw_scaled = shape_stroke_width(style.bond_line_width) * s

    page_width = plan.out_w_pt

    root = ET.Element("CDXML")
    root.set("BondLength", f"{bond_length_scaled:.12g}")
    root.set("BoldWidth", f"{bold_width_scaled:.12g}")
    root.set("LineWidth", f"{line_width_scaled:.12g}")
    root.set("HashSpacing", f"{hash_spacing_scaled:.12g}")
    root.set(
        "BondSpacing",
        f"{bond_spacing_scaled / bond_length_scaled * 100:.12g}",
    )
    root.set("InterpretChemically", "yes")
    root.set("FractionalWidths", "yes")
    root.set("CreationProgram", "Chemvas")

    if background == "white":
        root.set("bgcolor", "2")

    colors.index_for("#ffffff")
    colors.index_for("#000000")

    # Every element carries its scene rank and is sorted by it below, so the
    # order in which kinds are collected only decides the XML ids.
    z_elements: list[tuple[int, ET.Element]] = _serialize_ts_brackets(
        context, export_set, scene_rank, ids, colors, fonts, s, ox, oy
    )
    paint_ranges: dict[int, tuple[int, int]] = {}

    for frag_rank, frag_el in _serialize_fragments(
        components,
        model,
        ids,
        colors,
        fonts,
        s,
        ox,
        oy,
        context,
        scene_rank,
        label_plans,
        paint_ranges,
        documentary_bond_ids,
        documentary_caption_aryl_ids=export_layout.caption_aryl_ids,
        attached_marks=attached_marks,
    ):
        z_elements.append((frag_rank, frag_el))

    if label_bindings:
        z_elements.extend(
            _collect_aryl_label_caption_z_elements(
                context,
                export_layout.caption_aryl_ids,
                label_plans,
                scene_rank,
                ids,
                fonts,
                colors,
                s,
                ox,
                oy,
            )
        )

    bond_color_hex = context.renderer.bond_pen().color().name()
    z_elements.extend(
        _collect_documentary_contact_z_elements(
            context,
            model,
            documentary_bond_ids,
            contact_by_bond,
            scene_rank,
            ids,
            colors,
            s,
            ox,
            oy,
            line_width_scaled,
            bond_color_hex,
        )
    )

    for _idx, arrow_item in enumerate(context.state.arrow_items()):
        if arrow_item is None or arrow_item not in export_set:
            continue
        if not arrow_item.isVisible():
            continue
        record = context.arrows.record(arrow_item)
        el = _emit_arrow_or_line(
            record,
            ids,
            colors,
            s,
            ox,
            oy,
            arrow_lw_scaled,
            context,
            bond_color_hex=bond_color_hex,
        )
        rank = scene_rank.get(id(arrow_item), 0)
        z_elements.append((rank, el))
        for child in arrow_item.childItems():
            if child.data(0) == ARROW_LABEL_ROLE and child.isVisible():
                for caption in _emit_note(
                    child, context, ids, fonts, colors, s, ox, oy
                ):
                    z_elements.append((scene_rank.get(id(child), rank), caption))

    for rec_id in context.state.shape_state.order:
        rec = context.state.shape_state.records.get(rec_id)
        shape_item = context.state.scene_items_state.shape_items.get(rec_id)
        if rec is None or shape_item is None or shape_item not in export_set:
            continue
        if not shape_item.isVisible():
            continue
        el = _emit_shape(
            rec,
            ids,
            colors,
            s,
            ox,
            oy,
            shape_sw_scaled,
            bond_color_hex=bond_color_hex,
        )
        z_elements.append((scene_rank.get(id(shape_item), 0), el))

    note_elements, captions = _emit_notes(
        context, export_set, ids, fonts, colors, s, ox, oy, scene_rank, layout_reference
    )
    z_elements.extend(note_elements)

    z_elements.sort(key=lambda x: x[0])
    _assign_z([el for _, el in z_elements], paint_ranges)

    color_el = colors.to_element()
    font_el = fonts.to_element()

    if len(colors) > 0:
        root.insert(0, color_el)
    if len(fonts) > 0:
        root.insert(1 if len(colors) > 0 else 0, font_el)

    page = ET.SubElement(root, "page")
    page.set("id", str(ids.next()))
    page.set("Width", f"{page_width:.12g}")
    page.set("Height", f"{plan.out_h_pt:.12g}")
    page.set("BoundingBox", _bbox_attr(0, 0, page_width, plan.out_h_pt))

    if background == "white":
        page.set("bgcolor", "2")

    if not z_elements:
        raise CdxmlUnsupportedObjectError(
            "page",
            "1",
            "export would produce an empty page with no content",
        )

    for _, el in z_elements:
        page.append(el)

    _indent_preserving_text(root)
    if layout_reference is not None:
        reflow_cdxml_captions(
            captions,
            layout_reference,
            page_width=page_width,
            page_height=plan.out_h_pt,
            producer_xml=ET.tostring(root, encoding="utf-8", xml_declaration=True),
        )
    _indent_preserving_text(root)
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes


def _add_charged_atom_definitions(fragment: ET.Element, ids: _IdAllocator) -> None:
    """Keep visible labels/marks distinct from ChemDraw's parsed atom charge.

    ChemDraw reparses a plain P/O label and drops a conflicting Charge field.
    A defined fragment keeps that label while explicitly mapping every outer
    bond to its own internal connection point on the charged atom.
    """
    nodes = {node.attrib["id"]: node for node in fragment.findall("n")}
    for identity, node in nodes.items():
        label = node.find("t")
        charge = int(node.get("Charge", "0"))
        if not charge or label is None:
            continue
        atomic_number = node.get("Element", "6")
        symbol = next(k for k, v in ATOMIC_NUMBERS.items() if str(v) == atomic_number)
        del node.attrib["Charge"]
        node.attrib.pop("Element", None)
        node.set("NodeType", "Fragment")
        label.set("InterpretChemically", "yes")
        inner = ET.Element("fragment", id=str(ids.next()))
        node.insert(0, inner)
        atom = ET.SubElement(
            inner,
            "n",
            id=str(ids.next()),
            p=node.attrib["p"],
            Element=atomic_number,
            Charge=str(charge),
        )
        text = deepcopy(label)
        text.set("id", str(ids.next()))
        text.attrib.pop("Z", None)
        if "Isotope" in node.attrib:
            atom.set("Isotope", node.attrib.pop("Isotope"))
            # Keep both canonical runs. The charge inherits the symbol's style.
            _, symbol_run = text.findall("s")
        else:
            (symbol_run,) = text.findall("s")
            symbol_run.text = symbol
        sign = deepcopy(symbol_run)
        sign.set("face", str(int(sign.get("face", "0")) | _FACE_SUPERSCRIPT))
        sign.text = (str(abs(charge)) if abs(charge) != 1 else "") + (
            "+" if charge > 0 else "-"
        )
        text.append(sign)
        atom.append(text)
        bonds, points = [], []
        for bond in fragment.findall("b"):
            begin, end = bond.attrib["B"], bond.attrib["E"]
            if identity not in {begin, end}:
                continue
            neighbor = nodes[end if begin == identity else begin]
            bonds.append(bond.attrib["id"])
            connection = ET.SubElement(
                inner,
                "n",
                id=str(ids.next()),
                p=neighbor.attrib["p"],
                NodeType="ExternalConnectionPoint",
            )
            points.append(connection.attrib["id"])
            internal_bond = ET.SubElement(
                inner,
                "b",
                id=str(ids.next()),
                B=atom.attrib["id"],
                E=connection.attrib["id"],
            )
            if "Order" in bond.attrib:
                internal_bond.set("Order", bond.attrib["Order"])
        if len(points) > 1:
            node.set("BondOrdering", " ".join(bonds))
            inner.set("ConnectionOrder", " ".join(points))


def _add_generic_aryl_fragment(
    node: ET.Element,
    neighbor_point: tuple[float, float] | None,
    ids: _IdAllocator,
) -> None:
    """Keep Ar display separate from the native ARY query definition."""
    inner = ET.Element("fragment", id=str(ids.next()))
    node.insert(0, inner)
    query = ET.SubElement(
        inner,
        "n",
        id=str(ids.next()),
        p=node.attrib["p"],
        NodeType="GenericNickname",
        GenericNickname="ARY",
    )
    label = node.find("t")
    assert label is not None
    text = deepcopy(label)
    text.set("id", str(ids.next()))
    run = text.find("s")
    assert run is not None and len(text.findall("s")) == 1
    run.text = "ARY"
    query.append(text)
    if neighbor_point is not None:
        connection = ET.SubElement(
            inner,
            "n",
            id=str(ids.next()),
            p=_pt_attr(*neighbor_point),
            NodeType="ExternalConnectionPoint",
        )
        ET.SubElement(
            inner,
            "b",
            id=str(ids.next()),
            B=query.attrib["id"],
            E=connection.attrib["id"],
        )


def _add_nickname_fragment(
    n: ET.Element,
    definition: _FragmentDefinition,
    label_point: tuple[float, float],
    neighbor_point: tuple[float, float],
    ids: _IdAllocator,
) -> None:
    """Emit the contracted group's own atoms and its connection point.

    The connection point sits on the outside neighbour, so the outside bond
    and the internal attachment bond share one direction and one length.
    A group's formal charge (the PPh3 phosphonium) lives on its inner atom;
    the nickname node itself carries none.
    """
    px, py = label_point
    qx, qy = neighbor_point
    length = math.hypot(px - qx, py - qy)
    ux, uy = (px - qx) / length, (py - qy) / length
    vx, vy = -uy, ux

    inner = ET.SubElement(n, "fragment")
    inner.set("id", str(ids.next()))
    inner_ids: list[int] = []
    charges = dict(definition.charges)
    for index, ((atomic_number, hydrogens), (along, side)) in enumerate(
        zip(definition.atoms, definition.layout, strict=True)
    ):
        node_id = ids.next()
        inner_ids.append(node_id)
        node = ET.SubElement(inner, "n")
        node.set("id", str(node_id))
        node.set(
            "p",
            _pt_attr(
                px + length * (along * ux + side * vx),
                py + length * (along * uy + side * vy),
            ),
        )
        if atomic_number != 6:
            node.set("Element", str(atomic_number))
        if charges.get(index, 0):
            node.set("Charge", str(charges[index]))
        node.set("NumHydrogens", str(hydrogens))
    connection_id = ids.next()
    connection = ET.SubElement(inner, "n")
    connection.set("id", str(connection_id))
    connection.set("p", _pt_attr(qx, qy))
    connection.set("NodeType", "ExternalConnectionPoint")
    for first, second, order in (*definition.bonds, (0, -1, 1)):
        bond = ET.SubElement(inner, "b")
        bond.set("id", str(ids.next()))
        bond.set("B", str(inner_ids[first]))
        bond.set("E", str(connection_id if second == -1 else inner_ids[second]))
        if order != 1:
            bond.set("Order", str(order))


# ── Atom label emission ────────────────────────────────────────────────


def _build_atom_label_element(
    ids: _IdAllocator,
    fonts: _FontTable,
    colors: _ColorTable,
    scale: float,
    ox: float,
    oy: float,
    context: SceneRenderContext,
    atom_id: int,
    *,
    interpret_chemically: bool = False,
    node_label: bool = False,
    isotope_label: bool = False,
) -> ET.Element:
    from PyQt6.QtGui import QFontInfo

    renderer = context.renderer
    atom_font = renderer.atom_font()
    alignment = "Left"
    if node_label:
        from chemvas.ui.canvas.graphics_items import AtomLabelItem

        item = context.state.atom_graphics_state.atom_items.get(atom_id)
        if isinstance(item, AtomLabelItem) and item.anchor_at_end:
            alignment = "Right"

    item_scale, scene_baseline_y, scene_label_x = _find_atom_item_info(
        context,
        atom_id,
        trailing=alignment == "Right",
        isotope_label=isotope_label,
    )
    pixel_size = _font_pixel_size(atom_font)
    label_size = pixel_size * item_scale * scale

    family = QFontInfo(atom_font).family()
    font_id = fonts.id_for(family)

    color_ref = "3"
    atom_obj = context.model.atoms.get(atom_id)
    if atom_obj is None:
        raise CdxmlUnsupportedObjectError(
            "atom", str(atom_id), "atom not found in model"
        )
    if atom_obj.color != "#000000":
        color_ref = str(colors.reference(atom_obj.color))

    face = _FACE_BOLD if atom_font.bold() else 0

    if scene_label_x is None or scene_baseline_y is None:
        raise CdxmlUnsupportedObjectError(
            "atom",
            str(atom_id),
            "atom label baseline could not be determined from scene item; "
            "the label owner or layout record is missing",
        )
    ax = _scale_coord(scene_label_x, ox, scale)
    ay = _scale_coord(scene_baseline_y, oy, scale)

    t = ET.Element("t")
    t.set("id", str(ids.next()))
    t.set("p", _pt_attr(ax, ay))
    if node_label:
        set_label_alignment(t, alignment, native=False)
    else:
        t.set("Justification", alignment)
    t.set("InterpretChemically", "yes" if interpret_chemically else "no")
    t.set("CaptionLineHeight", "1")

    s_el = ET.SubElement(t, "s")
    s_el.set("font", str(font_id))
    s_el.set("size", _font_size_attr(label_size))
    s_el.set("color", color_ref)
    if face:
        s_el.set("face", str(face))
    s_el.text = _validate_xml_text(
        atom_obj.element,
        "atom",
        str(atom_id),
    )
    return t


def _emit_documentary_aryl_caption(
    context: SceneRenderContext,
    atom_id: int,
    author_note: str,
    ids: _IdAllocator,
    fonts: _FontTable,
    colors: _ColorTable,
    scale: float,
    ox: float,
    oy: float,
) -> ET.Element:
    t = _build_atom_label_element(
        ids,
        fonts,
        colors,
        scale,
        ox,
        oy,
        context,
        atom_id,
        interpret_chemically=False,
        node_label=False,
    )
    _add_chemvas_string_objecttag(t, "ArylLabelAuthorNote", author_note)
    _add_chemvas_string_objecttag(
        t,
        "ArylLabelCaption",
        _documentary_aryl_caption_metadata(atom_id),
    )
    return t


def _add_atom_label(
    n: ET.Element,
    ids: _IdAllocator,
    fonts: _FontTable,
    colors: _ColorTable,
    scale: float,
    ox: float,
    oy: float,
    context: SceneRenderContext,
    atom_id: int,
    *,
    isotope: tuple[str, int] | None = None,
    interpret_chemically: bool = False,
) -> None:
    t = _build_atom_label_element(
        ids,
        fonts,
        colors,
        scale,
        ox,
        oy,
        context,
        atom_id,
        interpret_chemically=interpret_chemically,
        node_label=True,
        isotope_label=isotope is not None,
    )
    if isotope is not None:
        symbol, mass = isotope
        (symbol_run,) = t.findall("s")
        symbol_run.text = symbol
        mass_run = deepcopy(symbol_run)
        mass_run.set("face", str(int(mass_run.get("face", "0")) | _FACE_SUPERSCRIPT))
        mass_run.text = str(mass)
        t.insert(0, mass_run)
    n.append(t)


def _find_atom_item_info(
    context: SceneRenderContext,
    atom_id: int,
    *,
    trailing: bool = False,
    isotope_label: bool = False,
) -> tuple[float, float | None, float | None]:
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QFontMetricsF
    from PyQt6.QtWidgets import QGraphicsTextItem

    from chemvas.ui.canvas.graphics_items import AtomLabelItem

    item = context.state.atom_graphics_state.atom_items.get(atom_id)
    if item is None:
        return 1.0, None, None
    if not item.isVisible():
        raise CdxmlUnsupportedObjectError(
            "atom",
            str(atom_id),
            "hidden atom label item cannot be faithfully exported",
        )
    transform = item.sceneTransform()
    _check_transform_no_rotation(transform, "atom", str(atom_id))
    x_s = transform.m11()
    if x_s <= 0:
        return 1.0, None, None
    if not isinstance(item, QGraphicsTextItem):
        return x_s, None, None
    if trailing and isotope_label and isinstance(item, AtomLabelItem):
        # The mass may extend beyond the element or raise the painted line.
        # Only the normal run determines the right-justified caption endpoint.
        if item._layout is not None:
            for run in item._layout.runs:
                if run.role == "normal":
                    margin = item._doc_margin()
                    advance = QFontMetricsF(item.font()).horizontalAdvance(run.text)
                    end = item.mapToScene(
                        QPointF(margin + run.x + advance, margin + run.baseline)
                    )
                    return x_s, end.y(), end.x()
    document = item.document()
    if document is None:
        return x_s, None, None
    block = document.begin()
    if not block.isValid():
        return x_s, None, None
    layout = block.layout()
    if layout is None or layout.lineCount() == 0:
        return x_s, None, None
    line = layout.lineAt(0)
    local_x = layout.position().x() + line.x()
    local_baseline_y = layout.position().y() + line.y() + line.ascent()
    scene_label_x = (
        transform.m11() * local_x + transform.m21() * local_baseline_y + transform.dx()
    )
    scene_baseline_y = (
        transform.m12() * local_x + transform.m22() * local_baseline_y + transform.dy()
    )
    if trailing and isinstance(item, AtomLabelItem):
        scene_label_x += item.label_advance() * x_s
    return x_s, scene_baseline_y, scene_label_x


# ── Public API ─────────────────────────────────────────────────────────

__all__ = [
    "CdxmlLabelBinding",
    "CdxmlUnsupportedObjectError",
    "GroupsProvider",
    "LabelBindings",
    "preflight_cdxml",
    "serialize_cdxml",
]

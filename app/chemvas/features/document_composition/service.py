from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from html import escape
from typing import Any, cast

from chemvas.domain.document import (
    ARROW_LABEL_SIDES,
    CANVAS_FILE_VERSION,
    MAX_ARROW_LABEL_CHARS,
    MAX_DOCUMENT_IMAGE_BYTES,
    MAX_DOCUMENT_IMAGE_PIXELS,
    MAX_DOCUMENT_IMAGES,
    OPTIONAL_SETTINGS_KEYS,
    SETTINGS_KEYS,
    VALID_ARROW_KINDS,
    VALID_BOND_ORDERS,
    VALID_BOND_STYLES,
    Atom,
    Bond,
    MoleculeModel,
    bond_pair_key,
    build_document_payload,
    image_state_from_bytes,
    is_document_number,
    is_hex_color,
    serialize_model_state,
    serialize_settings,
)
from chemvas.domain.document.graph import reject_new_zero_length_bonds
from chemvas.domain.document.inspection import (
    document_annotations,
    document_model,
    inspect_component_inventory,
)
from chemvas.domain.document.schema import (
    VALID_SHAPE_KINDS,
    VALID_SHAPE_STROKES,
    VALID_TS_BRACKET_KINDS,
)
from chemvas.domain.document.state_validation import validate_settings_state
from chemvas.domain.isotopes import isotope_input, parse_isotope_label
from chemvas.domain.points import point_bounds
from chemvas.features.annotations import sanitize_note_html
from chemvas.features.insertion import AnnotationMarkPlacement
from chemvas.features.rendering import incompatible_bond_style_reason
from chemvas.features.smiles_depiction import (
    DrawnAtom,
    DrawnBond,
    MoleculeDepiction,
    ParsedSmiles,
    depiction_candidates,
    drawn_span,
    parse_smiles,
    verify_depiction,
)

COMPOSITION_FORMAT = "chemvas-document-composition"
COMPOSITION_VERSION = 3
SUPPORTED_COMPOSITION_VERSIONS = frozenset((1, 2, 3))
MAX_ATOMS = 4096
MAX_BONDS = 8192
MAX_MOLECULES = 64
# The clear gap between molecules laid out in a row, labels included.
MOLECULE_ROW_GAP_BOND_LENGTHS = 2.0
# Candidate drawings are also scored contracted to this scale to expose near
# misses between labels and bonds.
CLEARANCE_PROBE_SCALE = 0.8
MAX_SCENE_ITEMS = 4096
MAX_NOTE_RUNS = 256
MAX_ELECTRONIC_MARKS_PER_ATOM = 8
ELECTRONIC_MARK_DISTANCE_BOND_FRACTION = 0.55
_ROOT_REQUIRED = frozenset(("format", "version", "atoms", "bonds"))
_ROOT_ALLOWED = _ROOT_REQUIRED | {
    "notes",
    "arrows",
    "shapes",
    "ring_fills",
    "ts_brackets",
    "settings",
    "images",
    "molecules",
}
_MOLECULE_REQUIRED = frozenset(("smiles",))
_MOLECULE_ALLOWED = _MOLECULE_REQUIRED | {"x", "y"}
_ATOM_REQUIRED = frozenset(("id", "element", "x", "y"))
_ATOM_ALLOWED = _ATOM_REQUIRED | {
    "color",
    "explicit_label",
    "isotope",
    "formal_charge",
    "radical_electrons",
}
_BOND_REQUIRED = frozenset(("a", "b", "order"))
_BOND_ALLOWED = _BOND_REQUIRED | {"style", "color"}
_NOTE_REQUIRED = frozenset(("x", "y"))
_NOTE_ALLOWED = _NOTE_REQUIRED | {"text", "runs", "style", "rotation"}
_NOTE_STYLE_ALLOWED = frozenset(
    ("font_size", "font_weight", "italic", "color", "vertical_align")
)
_ARROW_REQUIRED = frozenset(("kind", "start", "end"))
_ARROW_ALLOWED = _ARROW_REQUIRED | {"control", "double", "labels", "color"}
_SHAPE_REQUIRED = frozenset(
    ("shape_kind", "left", "top", "right", "bottom", "stroke_style")
)
_SHAPE_ALLOWED = _SHAPE_REQUIRED | {"fill", "fill_alpha", "z"}
_RING_REQUIRED = frozenset(("atom_ids", "color", "alpha"))
_TS_BRACKET_REQUIRED = frozenset(("bracket_kind", "left", "top", "right", "bottom"))
_DEFAULT_BOND_STYLE = {1: "single", 2: "double", 3: "triple"}
_IMAGE_REQUIRED = frozenset(("source", "x", "y"))
_IMAGE_ALLOWED = _IMAGE_REQUIRED | {"width", "height", "opacity", "lock_aspect", "z"}


DepictionScorer = Callable[[dict[str, Any]], int]
"""Count the layout problems of a document state holding one candidate."""


@dataclass(frozen=True)
class ComposedMolecule:
    """Where one ``molecules`` entry landed in the composed document."""

    index: int
    smiles: str
    first_atom_id: int
    atom_count: int
    first_bond_index: int
    bond_count: int
    bounds: tuple[float, float, float, float]
    depiction: str
    parsed: ParsedSmiles

    def report(self) -> dict[str, object]:
        left, top, right, bottom = self.bounds
        first = self.first_atom_id
        return {
            "index": self.index,
            "smiles": self.smiles,
            "first_atom_id": first,
            "atom_count": self.atom_count,
            "bounds": {"left": left, "top": top, "right": right, "bottom": bottom},
            "unspecified_stereo": {
                "atoms": [first + atom for atom in self.parsed.unspecified_atoms],
                "double_bonds": [
                    [first + a, first + b]
                    for a, b in self.parsed.unspecified_double_bonds
                ],
            },
        }


@dataclass(frozen=True)
class CompositionResult:
    state: dict[str, Any]
    molecules: tuple[ComposedMolecule, ...] = ()


def compose_document_state(
    composition: object,
    *,
    image_source_reader: Callable[[str], bytes] | None = None,
    show_isolated_carbons: bool = False,
) -> dict[str, Any]:
    """Compose a document state from a strict composition.

    ``show_isolated_carbons`` labels a carbon that has no bond and does not set
    ``explicit_label``, so it stays visible. An explicit ``false`` is kept, and
    no hydrogens are inferred. Isotope labels always display explicitly.
    """
    return compose_document(
        composition,
        image_source_reader=image_source_reader,
        show_isolated_carbons=show_isolated_carbons,
    ).state


def compose_document(
    composition: object,
    *,
    image_source_reader: Callable[[str], bytes] | None = None,
    show_isolated_carbons: bool = False,
    depiction_scorer: DepictionScorer | None = None,
) -> CompositionResult:
    """Compose a document and report where each SMILES molecule was drawn.

    ``depiction_scorer`` ranks the candidate drawings of each molecule; the
    lowest score wins and ties keep the fixed candidate order. Without it the
    first verified candidate is used. Every molecule drawing is rebuilt from
    the final atoms, bonds and marks and compared with its SMILES.
    """
    root = _mapping(composition, "composition")
    version = root.get("version")
    molecules_value = root.get("molecules")
    required = _ROOT_REQUIRED
    if (
        type(version) is int
        and version == 3
        and isinstance(molecules_value, list)
        and molecules_value
    ):
        required = _ROOT_REQUIRED - {"atoms", "bonds"}
    _keys(root, required=required, allowed=_ROOT_ALLOWED, name="composition")
    if root.get("format") != COMPOSITION_FORMAT:
        raise ValueError(f"composition format must be {COMPOSITION_FORMAT!r}")
    if type(version) is not int or version not in SUPPORTED_COMPOSITION_VERSIONS:
        raise ValueError(
            "unsupported composition version; supported versions are 1, 2 and 3"
        )
    if version in (1, 2) and "molecules" in root:
        raise ValueError("molecules requires composition version 3")
    if root["version"] == 1:
        for collection, field in (
            ("notes", "rotation"),
            ("images", "z"),
            ("shapes", "z"),
        ):
            for item in _list(
                root.get(collection, []), collection, maximum=MAX_SCENE_ITEMS
            ):
                if isinstance(item, Mapping) and field in item:
                    raise ValueError(
                        f"{collection}.{field} requires composition version 2"
                    )

    raw_atoms = _list(root.get("atoms", []), "atoms", maximum=MAX_ATOMS)
    raw_bonds = _list(root.get("bonds", []), "bonds", maximum=MAX_BONDS)
    model = MoleculeModel()
    _append_structure(
        model, raw_atoms, raw_bonds, show_isolated_carbons=show_isolated_carbons
    )
    molecules: tuple[ComposedMolecule, ...] = ()
    parsed, positions = _parse_molecules(
        root.get("molecules", []),
        atom_count=len(model.atoms),
        bond_count=len(model.bonds),
    )
    settings = _settings(root.get("settings"))
    bond_length = float(cast("Any", settings["bond_length_px"]))
    if parsed:
        molecules = _append_molecules(
            model,
            parsed,
            positions,
            bond_length=bond_length,
            settings_value=root.get("settings"),
            scorer=depiction_scorer,
            show_isolated_carbons=show_isolated_carbons,
        )
    notes = _notes(root.get("notes", []))
    arrows = _arrows(root.get("arrows", []))
    shapes = _shapes(root.get("shapes", []))
    ring_fills = _ring_fills(root.get("ring_fills", []), model.atoms)
    ts_brackets = _ts_brackets(root.get("ts_brackets", []))
    images = _images(root.get("images", []), image_source_reader)

    reject_new_zero_length_bonds(model)
    marks = _annotation_marks(
        model,
        model.atom_annotations,
        mark_distance=bond_length * ELECTRONIC_MARK_DISTANCE_BOND_FRACTION,
    )
    state: dict[str, Any] = {
        "model": serialize_model_state(model),
        "ring_fills": ring_fills,
        "notes": notes,
        "marks": marks,
        "arrows": arrows,
        "ts_brackets": ts_brackets,
        "shapes": shapes,
        "orbitals": [],
        "settings": settings,
        "last_smiles_input": None,
    }
    if images:
        state["images"] = images
    build_document_payload(state, CANVAS_FILE_VERSION)
    inventory = inspect_component_inventory(state)
    if molecules:
        _verify_model_molecules(inventory.model, molecules)
    return CompositionResult(state, molecules)


def verify_composed_molecules(
    state: Mapping[str, object],
    molecules: tuple[ComposedMolecule, ...],
    *,
    shown_positions: Mapping[int, tuple[float, float]] | None = None,
) -> None:
    """Rebuild each composed molecule from the drawn document and compare it.

    ``shown_positions`` holds the atoms that the renderer paints away from
    their stored coordinates.

    Labels, marks, bond orders and styles and coordinates are read from
    ``state``; only the SMILES and its free stereo come from the composition.
    """
    if not molecules:
        return
    model = document_model(state)
    model.atom_annotations = document_annotations(state, model)
    _verify_model_molecules(model, molecules, shown_positions=shown_positions)


def _bonds_by_molecule(
    model: MoleculeModel, molecules: tuple[ComposedMolecule, ...]
) -> list[list[Bond]]:
    """Keep document order and expose cross-molecule bonds to both checks."""
    # For one or two drawings, scanning directly costs less than indexing atoms.
    if len(molecules) <= 2:
        result = []
        for molecule in molecules:
            first = molecule.first_atom_id
            members = range(first, first + molecule.atom_count)
            result.append(
                [
                    bond
                    for bond in model.bonds
                    if bond is not None and (bond.a in members or bond.b in members)
                ]
            )
        return result

    owners: dict[int, set[int]] = {}
    grouped: list[list[Bond]] = [[] for _ in molecules]
    for index, molecule in enumerate(molecules):
        first = molecule.first_atom_id
        for atom_id in range(first, first + molecule.atom_count):
            owners.setdefault(atom_id, set()).add(index)
    empty: set[int] = set()
    for bond in model.bonds:
        if bond is not None:
            for index in owners.get(bond.a, empty) | owners.get(bond.b, empty):
                grouped[index].append(bond)
    return grouped


def _verify_model_molecules(
    model: MoleculeModel,
    molecules: tuple[ComposedMolecule, ...],
    *,
    shown_positions: Mapping[int, tuple[float, float]] | None = None,
) -> None:
    annotations = model.atom_annotations
    grouped = _bonds_by_molecule(model, molecules)
    positions = shown_positions or {}
    for molecule, bonds in zip(molecules, grouped, strict=True):
        first = molecule.first_atom_id
        members = range(first, first + molecule.atom_count)
        drawn_atoms: list[DrawnAtom] = []
        for atom_id in members:
            atom = model.atoms.get(atom_id)
            if atom is None:
                raise ValueError(
                    f"molecule {molecule.index} atom {atom_id} is missing from the "
                    "drawing"
                )
            annotation = annotations.get(atom_id, {})
            x, y = positions.get(atom_id, (atom.x, atom.y))
            drawn_atoms.append(
                DrawnAtom(
                    atom.element,
                    x,
                    y,
                    explicit_label=atom.explicit_label,
                    formal_charge=annotation.get("formal_charge", 0),
                    radical_electrons=annotation.get("radical_electrons", 0),
                )
            )
        drawn_bonds = [
            DrawnBond(bond.a - first, bond.b - first, bond.order, bond.style)
            for bond in bonds
        ]
        try:
            verify_depiction(molecule.parsed, drawn_atoms, drawn_bonds)
        except ValueError as exc:
            raise ValueError(
                f"molecule {molecule.index} failed verification: {exc}"
            ) from exc


def _parse_molecules(
    value: object, *, atom_count: int, bond_count: int
) -> tuple[list[ParsedSmiles], list[tuple[float, float]]]:
    """Validate all entries before layout. Empty positions select row layout."""
    entries = _list(value, "molecules", maximum=MAX_MOLECULES)
    positions: list[tuple[float, float]] = []
    parsed: list[ParsedSmiles] = []
    by_smiles: dict[str, ParsedSmiles] = {}
    for index, raw in enumerate(entries):
        name = f"molecule {index}"
        entry = _mapping(raw, name)
        _keys(entry, required=_MOLECULE_REQUIRED, allowed=_MOLECULE_ALLOWED, name=name)
        if ("x" in entry) != ("y" in entry):
            raise ValueError(f"{name} must give both x and y or neither")
        if "x" in entry:
            positions.append(
                (_number(entry["x"], f"{name} x"), _number(entry["y"], f"{name} y"))
            )
        smiles = entry["smiles"]
        if isinstance(smiles, str) and smiles in by_smiles:
            # Each result exposes its own mutable RDKit molecule.
            parsed.append(deepcopy(by_smiles[smiles]))
        else:
            item = parse_smiles(smiles, name=name)
            by_smiles[item.smiles] = item
            parsed.append(item)
    if positions and len(positions) != len(parsed):
        raise ValueError(
            "molecules must either all give x and y or all omit them for a row layout"
        )
    if atom_count + sum(item.atom_count for item in parsed) > MAX_ATOMS:
        raise ValueError(f"atoms and molecules may contain at most {MAX_ATOMS} atoms")
    if bond_count + sum(item.molecule.GetNumBonds() for item in parsed) > MAX_BONDS:
        raise ValueError(f"bonds and molecules may contain at most {MAX_BONDS} bonds")
    return parsed, positions


def _append_molecules(
    model: MoleculeModel,
    parsed: list[ParsedSmiles],
    positions: list[tuple[float, float]],
    *,
    bond_length: float,
    settings_value: object,
    scorer: DepictionScorer | None,
    show_isolated_carbons: bool,
) -> tuple[ComposedMolecule, ...]:
    """Depict and place each SMILES, appending its atoms and bonds.

    Molecule atoms follow the explicit atoms in input order with contiguous
    ids; molecule bonds follow the explicit bonds.
    """
    chosen: dict[str, MoleculeDepiction] = {}
    for index, item in enumerate(parsed):
        if item.smiles not in chosen:
            chosen[item.smiles] = _chosen_depiction(
                partial(
                    depiction_candidates,
                    item,
                    bond_length=bond_length,
                    name=f"molecule {index}",
                ),
                settings_value=settings_value,
                scorer=scorer,
                show_isolated_carbons=show_isolated_carbons,
            )
    bounds = {key: _depiction_bounds(drawing) for key, drawing in chosen.items()}
    offsets = _molecule_offsets(
        parsed, chosen, bounds, positions, bond_length=bond_length
    )

    atoms: list[object] = []
    bonds: list[object] = []
    molecules: list[ComposedMolecule] = []
    for index, (item, (dx, dy)) in enumerate(zip(parsed, offsets, strict=True)):
        depiction = chosen[item.smiles]
        first_atom = model.next_atom_id + len(atoms)
        first_bond = len(model.bonds) + len(bonds)
        atoms.extend(
            _drawn_atom_record(first_atom + offset, atom, dx=dx, dy=dy)
            for offset, atom in enumerate(depiction.atoms)
        )
        bonds.extend(_drawn_bond_record(bond, first_atom) for bond in depiction.bonds)
        left, top, right, bottom = bounds[item.smiles]
        molecules.append(
            ComposedMolecule(
                index=index,
                smiles=item.smiles,
                first_atom_id=first_atom,
                atom_count=item.atom_count,
                first_bond_index=first_bond,
                bond_count=len(depiction.bonds),
                bounds=(left + dx, top + dy, right + dx, bottom + dy),
                depiction=depiction.name,
                parsed=item,
            )
        )
    _append_structure(model, atoms, bonds, show_isolated_carbons=show_isolated_carbons)
    return tuple(molecules)


def _chosen_depiction(
    candidates_for: Callable[..., list[MoleculeDepiction]],
    *,
    settings_value: object,
    scorer: DepictionScorer | None,
    show_isolated_carbons: bool,
) -> MoleculeDepiction:
    """Pick the candidate with the fewest layout warnings.

    Ties go to the candidate that stays cleanest with its coordinates
    contracted to ``CLEARANCE_PROBE_SCALE`` around its centre, where labels
    keep their size, so near misses count against it. Remaining ties keep the
    fixed candidate order. Drawings turned by 90 degrees are tried only when
    every other candidate has a warning, and only fewer warnings select one.
    """
    candidates = candidates_for()
    if scorer is None:
        return candidates[0]

    def score(candidate: MoleculeDepiction, scale: float) -> int:
        composition: dict[str, object] = {
            "format": COMPOSITION_FORMAT,
            "version": 2,
            "atoms": [
                _drawn_atom_record(index, atom, scale=scale)
                for index, atom in enumerate(candidate.atoms)
            ],
            "bonds": [_drawn_bond_record(bond, 0) for bond in candidate.bonds],
        }
        if settings_value is not None:
            composition["settings"] = settings_value
        return scorer(
            compose_document_state(
                composition, show_isolated_carbons=show_isolated_carbons
            )
        )

    def best_of(
        options: list[MoleculeDepiction],
    ) -> tuple[tuple[int, int], MoleculeDepiction]:
        best: tuple[tuple[int, int], MoleculeDepiction] | None = None
        for candidate in options:
            warnings = score(candidate, 1.0)
            if best is not None and warnings > best[0][0]:
                continue
            ranked = (warnings, score(candidate, CLEARANCE_PROBE_SCALE))
            if best is None or ranked < best[0]:
                best = (ranked, candidate)
            if ranked == (0, 0):
                break
        assert best is not None
        return best

    (warnings, _), depiction = best_of(candidates)
    if warnings and (turned := candidates_for(quarter_turns=True)):
        (turned_warnings, _), turned_depiction = best_of(turned)
        if turned_warnings < warnings:
            return turned_depiction
    return depiction


def _depiction_bounds(
    depiction: MoleculeDepiction,
) -> tuple[float, float, float, float]:
    bounds = point_bounds((atom.x, atom.y) for atom in depiction.atoms)
    assert bounds is not None
    return bounds


def _molecule_offsets(
    parsed: list[ParsedSmiles],
    chosen: Mapping[str, MoleculeDepiction],
    bounds_by_smiles: Mapping[str, tuple[float, float, float, float]],
    positions: list[tuple[float, float]],
    *,
    bond_length: float,
) -> list[tuple[float, float]]:
    """Centre each molecule's atom bounds on its position or in one row.

    The row runs left to right in input order on the y = 0 midline, centred
    on x = 0, with a clear gap of two bond lengths between the molecules'
    estimated edges, labels included.
    """
    bounds = [bounds_by_smiles[item.smiles] for item in parsed]
    centres = [
        ((left + right) / 2.0, (top + bottom) / 2.0)
        for left, top, right, bottom in bounds
    ]
    if positions:
        return [
            (x - cx, y - cy)
            for (x, y), (cx, cy) in zip(positions, centres, strict=True)
        ]
    gap = MOLECULE_ROW_GAP_BOND_LENGTHS * bond_length
    offsets: list[tuple[float, float]] = []
    cursor = 0.0
    spans = {
        key: drawn_span(drawing, bond_length=bond_length)
        for key, drawing in chosen.items()
    }
    for item, (_, cy) in zip(parsed, centres, strict=True):
        left, right = spans[item.smiles]
        offsets.append((cursor - left, -cy))
        cursor += right - left + gap
    # Centre the row by atom coordinates, as for a given position.
    row_left = min(box[0] + dx for box, (dx, _) in zip(bounds, offsets, strict=True))
    row_right = max(box[2] + dx for box, (dx, _) in zip(bounds, offsets, strict=True))
    middle = (row_left + row_right) / 2.0
    return [(dx - middle, dy) for dx, dy in offsets]


def _drawn_atom_record(
    atom_id: int,
    atom: DrawnAtom,
    *,
    dx: float = 0.0,
    dy: float = 0.0,
    scale: float = 1.0,
) -> dict[str, object]:
    record: dict[str, object] = {
        "id": atom_id,
        "element": atom.element,
        "x": atom.x * scale + dx,
        "y": atom.y * scale + dy,
    }
    if atom.isotope:
        record["isotope"] = atom.isotope
    if atom.explicit_label:
        record["explicit_label"] = True
    if atom.formal_charge:
        record["formal_charge"] = atom.formal_charge
    if atom.radical_electrons:
        record["radical_electrons"] = atom.radical_electrons
    return record


def _drawn_bond_record(bond: DrawnBond, first_atom: int) -> dict[str, object]:
    record: dict[str, object] = {
        "a": first_atom + bond.a,
        "b": first_atom + bond.b,
        "order": bond.order,
    }
    if bond.style in ("wedge", "hash"):
        record["style"] = bond.style
    return record


def _images(
    value: object,
    source_reader: Callable[[str], bytes] | None,
) -> list[dict[str, object]]:
    images: list[dict[str, object]] = []
    byte_count = 0
    pixel_count = 0
    for index, raw_image in enumerate(
        _list(value, "images", maximum=MAX_DOCUMENT_IMAGES)
    ):
        name = f"image {index}"
        image = _mapping(raw_image, name)
        _keys(image, required=_IMAGE_REQUIRED, allowed=_IMAGE_ALLOWED, name=name)
        source = image.get("source")
        if not isinstance(source, str) or not source.strip() or "\x00" in source:
            raise ValueError(f"{name} source must be a non-empty file path")
        _text(source, f"{name} source")
        if "://" in source or source.lower().startswith("data:"):
            raise ValueError(f"{name} source must be a local file path, not a URL")
        if source_reader is None:
            raise ValueError("Image compositions require an image_source_reader.")
        x = _number(image.get("x"), f"{name} x")
        y = _number(image.get("y"), f"{name} y")
        width = _number(image["width"], f"{name} width") if "width" in image else None
        height = (
            _number(image["height"], f"{name} height") if "height" in image else None
        )
        opacity = _number(image.get("opacity", 1.0), f"{name} opacity")
        lock_aspect = image.get("lock_aspect", True)
        if type(lock_aspect) is not bool:
            raise ValueError(f"{name} lock_aspect must be a boolean")
        try:
            data = source_reader(source)
        except (OSError, ValueError) as exc:
            raise ValueError(f"{name} source: {exc}") from exc
        byte_count += len(data)
        if byte_count > MAX_DOCUMENT_IMAGE_BYTES:
            raise ValueError("Combined image bytes exceed the 64 MiB document limit.")
        try:
            image_state = image_state_from_bytes(
                data,
                x=x,
                y=y,
                width=width,
                height=height,
                opacity=opacity,
                lock_aspect=lock_aspect,
                z=_number(image.get("z", -2.0), f"{name} z"),
            )
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        pixel_count += cast("int", image_state["pixel_width"]) * cast(
            "int", image_state["pixel_height"]
        )
        if pixel_count > MAX_DOCUMENT_IMAGE_PIXELS:
            raise ValueError(
                "Combined image pixels exceed the 100 million document limit."
            )
        images.append(image_state)
    return images


def _append_structure(
    model: MoleculeModel,
    raw_atoms: list[object],
    raw_bonds: list[object],
    *,
    show_isolated_carbons: bool,
) -> None:
    """Validate a disjoint batch using document IDs before extending the model."""
    atoms, annotations, unspecified_labels = _atoms(raw_atoms, start=model.next_atom_id)
    bonds, degrees = _bonds(raw_bonds, atoms, start=len(model.bonds))
    if show_isolated_carbons:
        _show_isolated_carbons(atoms, degrees, unspecified_labels)
    model.atoms.update(atoms)
    model.next_atom_id += len(atoms)
    model.atom_annotations.update(annotations)
    model.bonds.extend(bonds)


def _show_isolated_carbons(
    atoms: Mapping[int, Atom],
    degrees: Mapping[int, int],
    unspecified_labels: set[int],
) -> None:
    for atom_id in unspecified_labels:
        if degrees[atom_id]:
            continue
        atom = atoms[atom_id]
        if atom.element.upper() == "C":
            atom.explicit_label = True


def _atoms(
    raw_atoms: list[object],
    *,
    start: int,
) -> tuple[dict[int, Atom], dict[int, dict[str, int]], set[int]]:
    atoms: dict[int, Atom] = {}
    annotations: dict[int, dict[str, int]] = {}
    unspecified_labels: set[int] = set()
    for index, raw_atom in enumerate(raw_atoms, start=start):
        atom = _mapping(raw_atom, f"atom {index}")
        _keys(
            atom, required=_ATOM_REQUIRED, allowed=_ATOM_ALLOWED, name=f"atom {index}"
        )
        atom_id = _id(atom.get("id"), f"atom {index} id")
        if atom_id != index:
            raise ValueError("atom ids must be contiguous and ordered from 0")
        element = atom.get("element")
        if not isinstance(element, str) or not element.strip():
            raise ValueError(f"atom {index} element must be a non-empty string")
        color = _color(atom.get("color", "#000000"), f"atom {index} color")
        if "explicit_label" not in atom:
            unspecified_labels.add(atom_id)
        explicit_label = atom.get("explicit_label", False)
        if type(explicit_label) is not bool:
            raise ValueError(f"atom {index} explicit_label must be a boolean")
        label, isotope = isotope_input(element.strip(), atom)
        atoms[atom_id] = Atom(
            element=label,
            x=_number(atom.get("x"), f"atom {index} x"),
            y=_number(atom.get("y"), f"atom {index} y"),
            color=color,
            explicit_label=isotope or cast("bool", explicit_label),
        )
        annotation = _atom_annotation(atom, index)
        if annotation:
            annotations[atom_id] = annotation
    return atoms, annotations, unspecified_labels


def _bonds(
    raw_bonds: list[object], atoms: Mapping[int, Atom], *, start: int
) -> tuple[list[Bond | None], dict[int, int]]:
    bonds: list[Bond | None] = []
    degrees = dict.fromkeys(atoms, 0)
    default_doubles: list[Bond] = []
    seen_pairs: set[tuple[int, int]] = set()
    for index, raw_bond in enumerate(raw_bonds, start=start):
        bond = _mapping(raw_bond, f"bond {index}")
        _keys(
            bond, required=_BOND_REQUIRED, allowed=_BOND_ALLOWED, name=f"bond {index}"
        )
        a = _id(bond.get("a"), f"bond {index} a")
        b = _id(bond.get("b"), f"bond {index} b")
        if a == b or a not in atoms or b not in atoms:
            raise ValueError(f"bond {index} endpoints must reference distinct atoms")
        pair = bond_pair_key(a, b)
        if pair in seen_pairs:
            raise ValueError(f"bond {index} duplicates an existing atom pair")
        seen_pairs.add(pair)
        order = bond.get("order")
        if type(order) is not int or order not in VALID_BOND_ORDERS:
            raise ValueError(f"bond {index} order must be 1, 2, or 3")
        normalized_order = cast("int", order)
        style = bond.get("style", _DEFAULT_BOND_STYLE[normalized_order])
        if not isinstance(style, str) or style not in VALID_BOND_STYLES:
            raise ValueError(f"bond {index} style is not supported")
        reason = incompatible_bond_style_reason(style, normalized_order)
        if reason is not None:
            raise ValueError(f"bond {index} {reason}")
        validated = Bond(
            a=a,
            b=b,
            order=normalized_order,
            style=style,
            color=_color(bond.get("color", "#000000"), f"bond {index} color"),
        )
        bonds.append(validated)
        degrees[a] += 1
        degrees[b] += 1
        if normalized_order == 2 and "style" not in bond:
            default_doubles.append(validated)

    for double in default_doubles:
        if degrees[double.a] != 1 and degrees[double.b] != 1:
            continue
        ends = (atoms[double.a], atoms[double.b])
        if all(atom.element != "C" or atom.explicit_label for atom in ends) and any(
            parse_isotope_label(atom.element) is not None for atom in ends
        ):
            double.style = "double_center"
    return bonds, degrees


def _settings(value: object) -> dict[str, object]:
    settings = cast(
        "dict[str, object]",
        serialize_settings(
            bond_length_px=20.0,
            arrow_line_width=1.5,
            arrow_head_scale=0.3,
            orbital_phase_enabled=False,
            text_font_size=12,
            text_font_weight=400,
            text_italic=False,
            sheet_size="A4",
            sheet_orientation="landscape",
        ),
    )
    if value is None:
        return settings
    overrides = _mapping(value, "settings")
    # A composition may override any subset; the document contract itself
    # requires the full key set, which `validate_settings_state` enforces
    # below once the defaults have been filled in.
    if not set(overrides) <= SETTINGS_KEYS | OPTIONAL_SETTINGS_KEYS:
        unknown = sorted(
            str(key) for key in set(overrides) - SETTINGS_KEYS - OPTIONAL_SETTINGS_KEYS
        )
        raise ValueError(f"settings has unknown keys: {unknown}")
    # Composition is a bounded authoring API even though persisted documents
    # documents retain their older, unbounded-above compatibility contract.
    overridden_font_size = overrides.get("text_font_size")
    if type(overridden_font_size) is int and overridden_font_size > 96:
        raise ValueError(
            "Invalid Chemvas file. settings.text_font_size must be an integer from 6 to 96 in compositions."
        )
    # Validate exact JSON values before rounding can move them inside a limit.
    settings.update(overrides)
    validate_settings_state(settings)
    return {
        key: float(item) if isinstance(item, Decimal) else item
        for key, item in settings.items()
    }


def _notes(value: object) -> list[dict[str, object]]:
    entries = _list(value, "notes", maximum=MAX_SCENE_ITEMS)
    return [compose_note_state(note, index=index) for index, note in enumerate(entries)]


def compose_note_state(raw_note: object, *, index: int = 0) -> dict[str, object]:
    """Validate and serialize one composition note, including styled text runs."""
    note = _mapping(raw_note, f"note {index}")
    _keys(note, required=_NOTE_REQUIRED, allowed=_NOTE_ALLOWED, name=f"note {index}")
    if ("text" in note) == ("runs" in note):
        raise ValueError(f"note {index} requires exactly one of text or runs")
    state: dict[str, object] = {
        "x": _number(note.get("x"), f"note {index} x"),
        "y": _number(note.get("y"), f"note {index} y"),
    }
    if "rotation" in note:
        state["rotation"] = _number(note["rotation"], f"note {index} rotation")
    if "runs" in note:
        state["text"], state["html"] = _note_runs(note, index)
    else:
        text = _text(note.get("text"), f"note {index} text")
        state["text"] = text
        if "style" in note:
            state["html"] = _styled_note_html(text, note.get("style"), index)
    return state


def _styled_note_html(text: str, value: object, index: int) -> str:
    declarations = _note_style_css(value, f"note {index}")
    escaped_text = _note_text_html(text)
    return _safe_note_html(
        f'<p><span style="{declarations}">{escaped_text}</span></p>', index
    )


def _note_style_css(value: object, name: str) -> str:
    style = _mapping(value, f"{name} style")
    if not style or not set(style) <= _NOTE_STYLE_ALLOWED:
        raise ValueError(f"{name} style must use supported non-empty keys")
    declarations: list[str] = []
    if "font_size" in style:
        size = style["font_size"]
        if type(size) is not int or not 6 <= cast("int", size) <= 96:
            raise ValueError(f"{name} font_size must be an integer from 6 to 96")
        declarations.append(f"font-size:{size}pt")
    if "font_weight" in style:
        weight = style["font_weight"]
        if type(weight) is not int or weight not in range(100, 1000, 100):
            raise ValueError(f"{name} font_weight must be 100 through 900")
        declarations.append(f"font-weight:{weight}")
    if "italic" in style:
        italic = style["italic"]
        if type(italic) is not bool:
            raise ValueError(f"{name} italic must be a boolean")
        declarations.append("font-style:italic" if italic else "font-style:normal")
    if "color" in style:
        declarations.append(f"color:{_color(style['color'], f'{name} color')}")
    if "vertical_align" in style:
        alignment = style["vertical_align"]
        if not isinstance(alignment, str) or alignment not in {
            "baseline",
            "sub",
            "super",
        }:
            raise ValueError(f"{name} vertical_align must be baseline, sub, or super")
        declarations.append(f"vertical-align:{alignment}")
    return ";".join(declarations)


def _note_runs(note: Mapping[str, object], index: int) -> tuple[str, str]:
    runs = _list(note["runs"], f"note {index} runs", maximum=MAX_NOTE_RUNS)
    if not runs:
        raise ValueError(f"note {index} runs must not be empty")
    texts: list[str] = []
    spans: list[str] = []
    previous_ended_with_cr = False
    for run_index, raw in enumerate(runs):
        name = f"note {index} run {run_index}"
        run = _mapping(raw, name)
        _keys(run, required=frozenset(("text",)), allowed={"text", "style"}, name=name)
        text = _text(run.get("text"), f"{name} text")
        texts.append(text)
        # A CRLF belongs to the concatenated source, even across empty runs.
        html_text = (
            text[1:] if previous_ended_with_cr and text.startswith("\n") else text
        )
        if text:
            previous_ended_with_cr = text.endswith("\r")
        span = _note_text_html(html_text)
        if "style" in run:
            css = _note_style_css(run["style"], name)
            span = f'<span style="{css}">{span}</span>'
        spans.append(span)
    html = "".join(spans)
    if "style" in note:
        css = _note_style_css(note["style"], f"note {index}")
        html = f'<span style="{css}">{html}</span>'
    # The sanitizer supplies Qt's paragraph whitespace policy; preserve spaces
    # across run boundaries rather than letting HTML collapse the source text.
    return "".join(texts), _safe_note_html(f"<p>{html}</p>", index)


def _note_text_html(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return escape(normalized, quote=False).replace("\n", "<br>")


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(
            f"{name} must contain valid Unicode (no lone surrogates)"
        ) from exc
    return value


def _safe_note_html(raw_html: str, index: int) -> str:
    sanitized = sanitize_note_html(raw_html)
    if sanitized is None:
        raise ValueError(f"note {index} style could not be represented safely")
    return sanitized


def _arrows(value: object) -> list[dict[str, object]]:
    arrows: list[dict[str, object]] = []
    for index, raw_arrow in enumerate(_list(value, "arrows", maximum=MAX_SCENE_ITEMS)):
        arrow = _mapping(raw_arrow, f"arrow {index}")
        _keys(
            arrow,
            required=_ARROW_REQUIRED,
            allowed=_ARROW_ALLOWED,
            name=f"arrow {index}",
        )
        kind = arrow.get("kind")
        if not isinstance(kind, str) or kind not in VALID_ARROW_KINDS:
            raise ValueError(
                f"arrow {index} kind is not supported; choose from {sorted(VALID_ARROW_KINDS)}"
            )
        state: dict[str, object] = {
            "kind": kind,
            "start": list(_point(arrow.get("start"), f"arrow {index} start")),
            "end": list(_point(arrow.get("end"), f"arrow {index} end")),
        }
        if "control" in arrow:
            if kind not in {"curved_single", "curved_double"}:
                raise ValueError(
                    f"arrow {index} control is only supported for curved arrows"
                )
            state["control"] = list(_point(arrow["control"], f"arrow {index} control"))
        if "double" in arrow:
            if type(arrow["double"]) is not bool:
                raise ValueError(f"arrow {index} double must be a boolean")
            state["double"] = arrow["double"]
        if kind in {"curved_single", "curved_double"}:
            double = kind == "curved_double"
            if "double" in arrow and arrow["double"] != double:
                raise ValueError(f"arrow {index} double must agree with kind")
            state["double"] = double
        if "color" in arrow:
            state["color"] = _color(arrow["color"], f"arrow {index} color")
        if "labels" in arrow:
            labels = _mapping(arrow["labels"], f"arrow {index} labels")
            if not labels or not set(labels) <= ARROW_LABEL_SIDES:
                raise ValueError(
                    f"arrow {index} labels must contain above and/or below; "
                    "omit labels for an unlabelled arrow"
                )
            for side, text in labels.items():
                if type(text) is not str or not text.strip():
                    raise ValueError(
                        f"arrow {index} labels.{side} must be a non-empty string; "
                        "omit unused sides"
                    )
                if len(text) > MAX_ARROW_LABEL_CHARS:
                    raise ValueError(
                        f"arrow {index} labels.{side} exceeds "
                        f"{MAX_ARROW_LABEL_CHARS} characters"
                    )
            state["labels"] = dict(labels)
        arrows.append(state)
    return arrows


def _ts_brackets(value: object) -> list[dict[str, object]]:
    brackets: list[dict[str, object]] = []
    for index, raw in enumerate(_list(value, "ts_brackets", maximum=MAX_SCENE_ITEMS)):
        name = f"ts_bracket {index}"
        bracket = _mapping(raw, name)
        _keys(
            bracket,
            required=_TS_BRACKET_REQUIRED,
            allowed=_TS_BRACKET_REQUIRED,
            name=name,
        )
        kind = bracket.get("bracket_kind")
        if not isinstance(kind, str) or kind not in VALID_TS_BRACKET_KINDS:
            raise ValueError(f"{name} bracket_kind is not supported")
        state: dict[str, object] = {"kind": "ts_bracket", "bracket_kind": kind}
        for key in ("left", "top", "right", "bottom"):
            state[key] = _number(bracket.get(key), f"{name} {key}")
        brackets.append(state)
    return brackets


def _shapes(value: object) -> list[dict[str, object]]:
    shapes: list[dict[str, object]] = []
    for index, raw_shape in enumerate(_list(value, "shapes", maximum=MAX_SCENE_ITEMS)):
        shape = _mapping(raw_shape, f"shape {index}")
        _keys(
            shape,
            required=_SHAPE_REQUIRED,
            allowed=_SHAPE_ALLOWED,
            name=f"shape {index}",
        )
        shape_kind = shape.get("shape_kind")
        stroke_style = shape.get("stroke_style")
        if not isinstance(shape_kind, str) or shape_kind not in VALID_SHAPE_KINDS:
            raise ValueError(f"shape {index} kind is not supported")
        if not isinstance(stroke_style, str) or stroke_style not in VALID_SHAPE_STROKES:
            raise ValueError(f"shape {index} stroke_style is not supported")
        state: dict[str, object] = {
            "kind": "shape",
            "shape_kind": shape_kind,
            "stroke_style": stroke_style,
        }
        for key in ("left", "top", "right", "bottom"):
            state[key] = _number(shape.get(key), f"shape {index} {key}")
        if "z" in shape:
            state["z"] = _number(shape["z"], f"shape {index} z")
        if "fill" in shape:
            state["fill"] = _color(shape["fill"], f"shape {index} fill")
        if "fill_alpha" in shape:
            alpha = _number(shape["fill_alpha"], f"shape {index} fill_alpha")
            if not 0.0 <= alpha <= 1.0:
                raise ValueError(f"shape {index} fill_alpha must be from 0 to 1")
            state["fill_alpha"] = alpha
        shapes.append(state)
    return shapes


def _ring_fills(value: object, atoms: Mapping[int, Atom]) -> list[dict[str, object]]:
    fills: list[dict[str, object]] = []
    for index, raw_fill in enumerate(
        _list(value, "ring_fills", maximum=MAX_SCENE_ITEMS)
    ):
        fill = _mapping(raw_fill, f"ring_fill {index}")
        _keys(
            fill,
            required=_RING_REQUIRED,
            allowed=_RING_REQUIRED,
            name=f"ring_fill {index}",
        )
        raw_ids = _list(
            fill.get("atom_ids"), f"ring_fill {index} atom_ids", maximum=MAX_ATOMS
        )
        atom_ids = [_id(atom_id, f"ring_fill {index} atom_id") for atom_id in raw_ids]
        if len(atom_ids) < 3 or len(set(atom_ids)) != len(atom_ids):
            raise ValueError(
                f"ring_fill {index} must contain at least three unique atoms"
            )
        try:
            points = [[atoms[atom_id].x, atoms[atom_id].y] for atom_id in atom_ids]
        except KeyError as exc:
            raise ValueError(f"ring_fill {index} references an unknown atom") from exc
        alpha = _number(fill.get("alpha"), f"ring_fill {index} alpha")
        if not 0.0 <= alpha <= 1.0:
            raise ValueError(f"ring_fill {index} alpha must be from 0 to 1")
        fills.append(
            {
                "atom_ids": atom_ids,
                "points": points,
                "color": _color(fill.get("color"), f"ring_fill {index} color"),
                "alpha": alpha,
            }
        )
    return fills


def _annotation_marks(
    model: MoleculeModel,
    annotations: Mapping[int, Mapping[str, int]],
    *,
    mark_distance: float,
) -> list[dict[str, object]]:
    marks: list[dict[str, object]] = []
    placement = AnnotationMarkPlacement(model)
    for atom_id, annotation in sorted(annotations.items()):
        atom = model.atoms[atom_id]
        for kind, (direction_x, direction_y) in placement.marks_for_atom(
            atom_id, annotation
        ):
            dx = direction_x * mark_distance
            dy = direction_y * mark_distance
            marks.append(
                {
                    "kind": kind,
                    "text": None,
                    "atom_id": atom_id,
                    "dx": dx,
                    "dy": dy,
                    "x": atom.x + dx,
                    "y": atom.y + dy,
                }
            )
    return marks


def _atom_annotation(atom: Mapping[str, object], index: int) -> dict[str, int]:
    formal_charge = atom.get("formal_charge", 0)
    radical_electrons = atom.get("radical_electrons", 0)
    if type(formal_charge) is not int:
        raise ValueError(f"atom {index} formal_charge must be an integer")
    if type(radical_electrons) is not int or cast("int", radical_electrons) < 0:
        raise ValueError(
            f"atom {index} radical_electrons must be a nonnegative integer"
        )
    if (
        abs(cast("int", formal_charge)) + cast("int", radical_electrons)
        > MAX_ELECTRONIC_MARKS_PER_ATOM
    ):
        raise ValueError(
            f"atom {index} may have at most {MAX_ELECTRONIC_MARKS_PER_ATOM} electronic marks"
        )
    annotation: dict[str, int] = {}
    if formal_charge:
        annotation["formal_charge"] = cast("int", formal_charge)
    if radical_electrons:
        annotation["radical_electrons"] = cast("int", radical_electrons)
    return annotation


def _mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise ValueError(f"{name} must be a JSON object")
    return cast("Mapping[str, object]", value)


def _list(value: object, name: str, *, maximum: int) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a JSON array")
    if len(value) > maximum:
        raise ValueError(f"{name} may contain at most {maximum} entries")
    return cast("list[object]", value)


def _keys(
    value: Mapping[str, object],
    *,
    required: frozenset[str],
    allowed: frozenset[str] | set[str],
    name: str,
) -> None:
    if not required <= set(value) or not set(value) <= set(allowed):
        missing = sorted(required - set(value))
        unknown = sorted(str(key) for key in set(value) - set(allowed))
        raise ValueError(
            f"{name} has missing or unknown keys: missing={missing}, unknown={unknown}"
        )


def _id(value: object, name: str) -> int:
    if type(value) is not int or cast("int", value) < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return cast("int", value)


def _number(value: object, name: str) -> float:
    if not is_document_number(value):
        raise ValueError(f"{name} must be a finite JSON-safe number")
    return float(cast("Any", value))


def _color(value: object, name: str) -> str:
    if not is_hex_color(value):
        raise ValueError(f"{name} must be hexadecimal")
    return cast("str", value)


def _point(value: object, name: str) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{name} must be a two-number array")
    return _number(value[0], f"{name} x"), _number(value[1], f"{name} y")


__all__ = [
    "COMPOSITION_FORMAT",
    "COMPOSITION_VERSION",
    "MAX_ATOMS",
    "MAX_BONDS",
    "MAX_MOLECULES",
    "MAX_SCENE_ITEMS",
    "ComposedMolecule",
    "CompositionResult",
    "DepictionScorer",
    "compose_document",
    "compose_document_state",
    "compose_note_state",
    "verify_composed_molecules",
]

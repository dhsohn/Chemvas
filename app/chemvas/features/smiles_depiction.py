"""SMILES parsing, Kekulé 2D depiction and verification of drawn molecules.

RDKit loads only inside these functions, so importing this module costs
nothing. Coordinates use the canvas convention: ``y`` points down. Wedge and
hash bonds start at their narrow end, the stereocentre, as ``Bond.a``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, NamedTuple

from chemvas.domain.atom_aliases import ATOM_ALIAS_DEFINITIONS
from chemvas.domain.document.bond_compatibility import DEFAULT_BOND_STYLE_BY_ORDER
from chemvas.domain.elements import ATOMIC_NUMBERS
from chemvas.domain.isotopes import isotope_input, parse_isotope_label
from chemvas.domain.points import point_bounds
from chemvas.features.annotations import (
    hydride_display_text,
    hydride_hydrogen_text,
    split_hydride_label,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from rdkit import Chem

MAX_SMILES_CHARS = 1000
MAX_MOLECULE_ATOMS = 1000
# The clear gap between the disconnected fragments of one entry.
FRAGMENT_GAP_BOND_LENGTHS = 1.5
# Estimated atom-label ink in bond lengths; the label font follows the bond.
_LETTER_WIDTH = 0.55
_DIGIT_WIDTH = 0.35
_MARK_WIDTH = 0.55
_WHITESPACE = re.compile(r"\s")
_HYDROGENS_FIRST = re.compile(r"H(\d*)([A-Z][a-z]?)")
_PLAIN_BOND_STYLES = frozenset(
    ("single", "double", "double_center", "double_outer", "double_left", "triple")
)
_STEREO_BOND_STYLES = frozenset(("wedge", "hash"))
# Orientations applied to RDKit coordinates (y up), in preference order.
_ORIENTATIONS = (
    ("", 1.0, 1.0),
    ("mirror-x", -1.0, 1.0),
    ("mirror-y", 1.0, -1.0),
    ("rotate-180", -1.0, -1.0),
)
# The same drawings turned upright.
_QUARTER_TURNS = (("rotate-90", 1.0, 1.0), ("rotate-270", -1.0, -1.0))

# A substituent within about 3 degrees of a double bond's axis shows no side.
_AXIS_SINE = 0.05


@dataclass(frozen=True)
class DrawnAtom:
    """One atom as stored for drawing: the label text carries the hydrogens."""

    element: str
    x: float
    y: float
    explicit_label: bool = False
    isotope: int = 0
    formal_charge: int = 0
    radical_electrons: int = 0


@dataclass(frozen=True)
class DrawnBond:
    a: int
    b: int
    order: int
    style: str


@dataclass(frozen=True)
class MoleculeDepiction:
    """A candidate drawing in local atom indices, its bounds centred on 0, 0."""

    name: str
    atoms: tuple[DrawnAtom, ...]
    bonds: tuple[DrawnBond, ...]


@dataclass(frozen=True)
class ParsedSmiles:
    """A validated SMILES entry and the stereo it leaves undefined.

    ``unspecified_atoms`` and ``unspecified_double_bonds`` use input atom
    order, which is also the drawn atom order.
    """

    smiles: str
    canonical: str
    atom_count: int
    unspecified_atoms: tuple[int, ...]
    unspecified_double_bonds: tuple[tuple[int, int], ...]
    molecule: Any


def _smiles_parser_params() -> Chem.SmilesParserParams:
    from rdkit import Chem

    params = Chem.SmilesParserParams()
    # The bundled stubs mistype these boolean attributes.
    params.allowCXSMILES = False  # type: ignore[assignment]
    params.parseName = False  # type: ignore[assignment]
    params.sanitize = False  # type: ignore[assignment]
    return params


def parse_smiles(smiles: object, *, name: str) -> ParsedSmiles:
    """Validate one SMILES string, raising ``ValueError`` with ``name``."""
    if not isinstance(smiles, str) or not smiles.strip():
        raise ValueError(f"{name} smiles must be a non-empty string")
    if len(smiles) > MAX_SMILES_CHARS:
        raise ValueError(f"{name} smiles exceeds {MAX_SMILES_CHARS} characters")
    if _WHITESPACE.search(smiles):
        raise ValueError(
            f"{name} smiles must not contain whitespace or extensions such as "
            "CXSMILES or a name"
        )
    if not smiles.isascii():
        raise ValueError(f"{name} smiles must use ASCII characters")

    from rdkit import Chem, rdBase

    with rdBase.BlockLogs():
        params = _smiles_parser_params()
        raw = Chem.MolFromSmiles(smiles, params)
        if raw is None:
            raise ValueError(f"{name} smiles {smiles!r} could not be parsed")
        if raw.GetNumAtoms() == 0:
            raise ValueError(f"{name} smiles {smiles!r} contains no atoms")
        if raw.GetNumAtoms() > MAX_MOLECULE_ATOMS:
            raise ValueError(f"{name} may contain at most {MAX_MOLECULE_ATOMS} atoms")
        _reject_unsupported_input(raw, name)
        # Both stereo checks need the original marks before hydrogen removal.
        written_params = _smiles_parser_params()
        written_params.removeHs = False  # type: ignore[assignment]
        written = Chem.MolFromSmiles(smiles, written_params)
        _reject_cumulene_stereo(smiles, written, name)
        try:
            Chem.SanitizeMol(raw)
        except Exception as exc:  # RDKit raises several sanitization types.
            reason = str(exc).strip() or type(exc).__name__
            raise ValueError(
                f"{name} smiles {smiles!r} is not a valid structure: {reason}"
            ) from exc
        params.sanitize = True  # type: ignore[assignment]
        molecule = Chem.MolFromSmiles(smiles, params)
        if molecule is None:
            raise ValueError(f"{name} smiles {smiles!r} is not a valid structure")
        if molecule.GetNumAtoms() > MAX_MOLECULE_ATOMS:
            raise ValueError(f"{name} may contain at most {MAX_MOLECULE_ATOMS} atoms")
        _reject_unsupported_stereo(molecule, name)
        _reject_axial_stereo(smiles, written, molecule, name)
        for atom in molecule.GetAtoms():
            if atom.GetSymbol() not in ATOMIC_NUMBERS:
                raise ValueError(
                    f"{name} atom {atom.GetIdx()} element is not supported"
                )
            if atom.GetSymbol() in ATOM_ALIAS_DEFINITIONS and not atom.GetIsotope():
                raise ValueError(
                    f"{name} atom {atom.GetIdx()} would be labelled "
                    f"{atom.GetSymbol()}, which documents read as a group "
                    "abbreviation and not as the element"
                )
        unspecified_atoms, unspecified_bonds = _unspecified_stereo(molecule)
        return ParsedSmiles(
            smiles=smiles,
            canonical=_canonical_smiles(molecule),
            atom_count=molecule.GetNumAtoms(),
            unspecified_atoms=unspecified_atoms,
            unspecified_double_bonds=unspecified_bonds,
            molecule=molecule,
        )


def depiction_candidates(
    parsed: ParsedSmiles,
    *,
    bond_length: float,
    name: str,
    quarter_turns: bool = False,
) -> list[MoleculeDepiction]:
    """Return the distinct verified candidate drawings in preference order.

    CoordGen comes first, then RDKit's own layout without and with its ring
    templates, each straightened and then mirrored or rotated. Disconnected
    fragments, such as the ions of a salt, are set in a row in input order.
    Candidates whose drawing does not verify are dropped. ``quarter_turns``
    returns the layouts turned by 90 degrees either way instead.
    """
    from rdkit import Chem, rdBase
    from rdkit.Chem import rdDepictor

    candidates: list[MoleculeDepiction] = []
    seen: set[tuple[tuple[float, float], ...]] = set()
    with rdBase.BlockLogs():
        # Layout and orientation preserve atom indices and connectivity.
        fragments = sorted(Chem.GetMolFrags(parsed.molecule), key=min)
        backends = ["rdkit", "rdkit-templates"]
        if rdDepictor.IsCoordGenSupportAvailable():
            backends.insert(0, "coordgen")
        preferred = rdDepictor.GetPreferCoordGen()
        try:
            for backend in backends:
                laid_out = Chem.Mol(parsed.molecule)
                rdDepictor.SetPreferCoordGen(backend == "coordgen")
                rdDepictor.Compute2DCoords(
                    laid_out,
                    forceRDKit=backend != "coordgen",
                    useRingTemplates=backend == "rdkit-templates",
                )
                conformer = laid_out.GetConformer()
                if not all(
                    math.isfinite(value)
                    for index in range(laid_out.GetNumAtoms())
                    for value in _xy(conformer, index)
                ):
                    # CoordGen leaves hydrogen-only molecules unplaced.
                    continue
                if laid_out.GetNumBonds():
                    rdDepictor.StraightenDepiction(laid_out)
                positions = tuple(
                    _xy(conformer, index) for index in range(laid_out.GetNumAtoms())
                )
                scale = bond_length / _reference_length(laid_out, positions, backend)
                for suffix, sx, sy in (
                    _QUARTER_TURNS if quarter_turns else _ORIENTATIONS
                ):
                    depiction = _depiction(
                        laid_out,
                        positions,
                        fragments=fragments,
                        name=f"{backend}-{suffix}" if suffix else backend,
                        sx=sx * scale,
                        sy=sy * scale,
                        quarter_turn=quarter_turns,
                        bond_length=bond_length,
                        entry=name,
                    )
                    key = tuple(
                        (round(atom.x, 3), round(atom.y, 3)) for atom in depiction.atoms
                    )
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        verify_depiction(parsed, depiction.atoms, depiction.bonds)
                    except ValueError:
                        continue
                    candidates.append(depiction)
        finally:
            rdDepictor.SetPreferCoordGen(preferred)
    if not candidates and not quarter_turns:
        raise ValueError(
            f"{name} smiles {parsed.smiles!r} has no depiction that preserves "
            "its structure and stereochemistry"
        )
    return candidates


def verify_depiction(
    parsed: ParsedSmiles,
    atoms: Sequence[DrawnAtom],
    bonds: Sequence[DrawnBond],
) -> None:
    """Rebuild a molecule from drawn data only and compare it with the input.

    Stereo comes from wedge/hash styles and 2D coordinates, never from the
    parsed molecule. Only the stereo listed as unspecified is free.
    """
    from rdkit import rdBase

    with rdBase.BlockLogs():
        canonical = _rebuilt_canonical_smiles(parsed, atoms, bonds)
    if canonical != parsed.canonical:
        raise ValueError(
            f"drawn structure {canonical!r} does not match SMILES "
            f"{parsed.smiles!r} ({parsed.canonical!r})"
        )


def _drawn_bond_types() -> tuple[Chem.BondType, ...]:
    """RDKit types in drawing order after aromatic bonds have been Kekulized."""
    from rdkit import Chem

    return Chem.BondType.SINGLE, Chem.BondType.DOUBLE, Chem.BondType.TRIPLE


def _reject_unsupported_input(raw: Chem.Mol, name: str) -> None:
    from rdkit import Chem

    for atom in raw.GetAtoms():
        index = atom.GetIdx()
        if atom.GetAtomMapNum():
            raise ValueError(
                f"{name} atom {index} has an atom-map number; remove ':n' from "
                "the bracket atom"
            )
        if atom.GetAtomicNum() == 0 or atom.HasQuery():
            raise ValueError(
                f"{name} atom {index} is a dummy or query atom, which cannot be drawn"
            )
        if atom.GetChiralTag() not in (
            Chem.ChiralType.CHI_UNSPECIFIED,
            Chem.ChiralType.CHI_TETRAHEDRAL_CW,
            Chem.ChiralType.CHI_TETRAHEDRAL_CCW,
        ):
            raise ValueError(
                f"{name} atom {index} uses non-tetrahedral stereo, which is not "
                "supported"
            )
    allowed = (*_drawn_bond_types(), Chem.BondType.AROMATIC)
    for bond in raw.GetBonds():
        if bond.HasQuery() or bond.GetBondType() not in allowed:
            raise ValueError(
                f"{name} bond {bond.GetIdx()} is a {bond.GetBondType()} bond; only "
                "single, double, triple and aromatic bonds are supported"
            )


def _reject_cumulene_stereo(smiles: str, written: Chem.Mol, name: str) -> None:
    """Refuse stereo on cumulated double bonds, which RDKit drops silently."""
    from rdkit import Chem

    double: list[list[int]] = [[] for _ in range(written.GetNumAtoms())]
    directed: set[int] = set()
    for bond in written.GetBonds():
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if bond.GetBondType() == Chem.BondType.DOUBLE:
            double[a].append(b)
            double[b].append(a)
        elif bond.GetBondDir() != Chem.BondDir.NONE:
            directed.update((a, b))
    for index, neighbors in enumerate(double):
        if len(neighbors) == 2:
            atom = written.GetAtomWithIdx(index)
            if (
                atom.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED
                and atom.GetDegree() == 2
            ):
                raise ValueError(
                    f"{name} smiles {smiles!r} uses allene stereo, which cannot be "
                    "drawn; remove '@' from the cumulated carbon"
                )
        if len(neighbors) != 1 or index not in directed:
            continue
        # Walk from this end of the cumulated chain to the other.
        previous, current, count = index, neighbors[0], 1
        while len(double[current]) == 2:
            following = next(near for near in double[current] if near != previous)
            previous, current, count = current, following, count + 1
        if count >= 3 and count % 2 and current in directed:
            raise ValueError(
                f"{name} smiles {smiles!r} uses cumulene stereo, which cannot be "
                "drawn; remove '/' and '\\' next to the cumulated bonds"
            )


def _reject_axial_stereo(
    smiles: str, written: Chem.Mol, molecule: Chem.Mol, name: str
) -> None:
    """Refuse stereo across a ring and its exocyclic double bond.

    In ``C/C=C1\\CC[C@H](C)CC1`` the marks depend on each other. The SMILES
    parser drops them silently, although they describe one of two isomers.
    """
    from rdkit import Chem

    Chem.SanitizeMol(written)
    Chem.SetBondStereoFromDirections(written)
    centres = sum(
        info.type == Chem.StereoType.Atom_Tetrahedral
        for info in Chem.FindPotentialStereo(written, cleanIt=True, flagPossible=False)
    )
    kept = sum(
        atom.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED
        for atom in molecule.GetAtoms()
    )
    if centres > kept:
        raise ValueError(
            f"{name} smiles {smiles!r} uses axial stereo across a ring and a "
            "double bond, which cannot be drawn; remove '@', '/' and '\\' there"
        )


def _reject_unsupported_stereo(molecule: Chem.Mol, name: str) -> None:
    from rdkit import Chem

    if molecule.GetStereoGroups():
        raise ValueError(f"{name} uses enhanced stereo groups, which are unsupported")
    allowed = (
        Chem.BondStereo.STEREONONE,
        Chem.BondStereo.STEREOE,
        Chem.BondStereo.STEREOZ,
        Chem.BondStereo.STEREOCIS,
        Chem.BondStereo.STEREOTRANS,
    )
    for bond in molecule.GetBonds():
        if bond.GetStereo() not in allowed:
            raise ValueError(
                f"{name} bond {bond.GetIdx()} uses unsupported stereo "
                f"{bond.GetStereo()}"
            )


def _unspecified_stereo(
    molecule: Chem.Mol,
) -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
    from rdkit import Chem

    atoms: set[int] = set()
    bonds: set[tuple[int, int]] = set()
    for info in Chem.FindPotentialStereo(Chem.Mol(molecule)):
        if info.specified != Chem.StereoSpecified.Unspecified:
            continue
        if info.type == Chem.StereoType.Atom_Tetrahedral:
            atoms.add(info.centeredOn)
        elif info.type == Chem.StereoType.Bond_Double:
            bond = molecule.GetBondWithIdx(info.centeredOn)
            ends = sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))
            bonds.add((ends[0], ends[1]))
    return tuple(sorted(atoms)), tuple(sorted(bonds))


def _canonical_smiles(molecule: Chem.Mol) -> str:
    """Canonical isomeric SMILES, normalized by one parse round trip."""
    from rdkit import Chem

    # Writing all fragments at once would drop cis/trans set by hand.
    first = ".".join(
        Chem.MolFragmentToSmiles(molecule, list(fragment), isomericSmiles=True)
        for fragment in Chem.GetMolFrags(molecule)
    )
    reparsed = Chem.MolFromSmiles(first)
    if reparsed is None:
        return first
    return str(Chem.MolToSmiles(reparsed, isomericSmiles=True))


def _reference_length(
    molecule: Chem.Mol, positions: Sequence[tuple[float, float]], backend: str
) -> float:
    lengths = sorted(
        math.dist(
            positions[bond.GetBeginAtomIdx()],
            positions[bond.GetEndAtomIdx()],
        )
        for bond in molecule.GetBonds()
    )
    lengths = [length for length in lengths if length > 1e-6]
    if not lengths:
        return 1.0 if backend == "coordgen" else 1.5
    middle = len(lengths) // 2
    if len(lengths) % 2:
        return lengths[middle]
    return (lengths[middle - 1] + lengths[middle]) / 2.0


def _xy(conformer: Chem.Conformer, index: int) -> tuple[float, float]:
    position = conformer.GetAtomPosition(index)
    return float(position.x), float(position.y)


def _depiction(
    laid_out: Chem.Mol,
    positions: Sequence[tuple[float, float]],
    *,
    fragments: Sequence[Sequence[int]],
    name: str,
    sx: float,
    sy: float,
    quarter_turn: bool,
    bond_length: float,
    entry: str,
) -> MoleculeDepiction:
    """Scale and orient RDKit coordinates, then choose wedges on that image.

    RDKit's y axis points up and the canvas y axis points down, so the canvas
    stores ``-y``: the picture then looks exactly like the oriented RDKit
    conformer, on which the wedges are chosen.
    """
    from rdkit import Chem
    from rdkit.Geometry import Point3D

    molecule = Chem.Mol(laid_out)
    conformer = molecule.GetConformer()
    canvas_positions: list[tuple[float, float]] = []
    for index, (x, y) in enumerate(positions):
        if quarter_turn:
            x, y = -y, x
        x, y = x * sx, y * sy
        conformer.SetAtomPosition(index, Point3D(x, y, 0.0))
        canvas_positions.append((x, -y))
    Chem.Kekulize(molecule, clearAromaticFlags=True)
    Chem.WedgeMolBonds(molecule, conformer)

    valences = [0] * molecule.GetNumAtoms()
    bonds: list[DrawnBond] = []
    orders = {kind: order for order, kind in enumerate(_drawn_bond_types(), start=1)}
    for bond in molecule.GetBonds():
        order = orders[bond.GetBondType()]
        begin, end = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        valences[begin] += order
        valences[end] += order
        direction = bond.GetBondDir()
        style = DEFAULT_BOND_STYLE_BY_ORDER[order]
        if order == 1 and direction == Chem.BondDir.BEGINWEDGE:
            style = "wedge"
        elif order == 1 and direction == Chem.BondDir.BEGINDASH:
            style = "hash"
        # A wedge begins at its stereocentre, which is the narrow end ``a``.
        bonds.append(DrawnBond(a=begin, b=end, order=order, style=style))
    atoms = []
    for atom in molecule.GetAtoms():
        index = atom.GetIdx()
        x, y = canvas_positions[index]
        atoms.append(_drawn_atom(atom, x=x, y=y, valence=valences[index], entry=entry))
    atoms = _fragments_in_row(
        atoms,
        bonds,
        fragments,
        bond_length=bond_length,
    )
    left, top, right, bottom = drawn_atom_bounds(atoms)
    center_x = (left + right) / 2.0
    center_y = (top + bottom) / 2.0
    return MoleculeDepiction(
        name=name,
        atoms=tuple(
            replace(atom, x=atom.x - center_x, y=atom.y - center_y) for atom in atoms
        ),
        bonds=tuple(bonds),
    )


def _fragments_in_row(
    atoms: list[DrawnAtom],
    bonds: Sequence[DrawnBond],
    fragments: Sequence[Sequence[int]],
    *,
    bond_length: float,
) -> list[DrawnAtom]:
    """Put disconnected fragments left to right in input order on y = 0.

    Layout engines pack fragments closely enough that a counter-ion can sit at
    the end of a bond and read as bonded. The gap is clear of the labels.
    """
    if len(fragments) < 2:
        return atoms
    spans = _atom_spans(atoms, bonds, bond_length=bond_length)
    placed = list(atoms)
    cursor = 0.0
    for fragment in fragments:
        left = min(spans[index][0] for index in fragment)
        right = max(spans[index][1] for index in fragment)
        ys = [atoms[index].y for index in fragment]
        middle = (min(ys) + max(ys)) / 2.0
        for index in fragment:
            atom = atoms[index]
            placed[index] = replace(atom, x=atom.x - left + cursor, y=atom.y - middle)
        cursor += right - left + FRAGMENT_GAP_BOND_LENGTHS * bond_length
    return placed


def drawn_atom_bounds(
    atoms: Sequence[DrawnAtom],
) -> tuple[float, float, float, float]:
    """Return the coordinate bounds of a nonempty drawing, excluding labels."""
    bounds = point_bounds((atom.x, atom.y) for atom in atoms)
    assert bounds is not None
    return bounds


def drawn_span(
    depiction: MoleculeDepiction, *, bond_length: float
) -> tuple[float, float]:
    """Estimated left and right edges of a drawing including its labels."""
    spans = _atom_spans(depiction.atoms, depiction.bonds, bond_length=bond_length)
    return min(left for left, _ in spans), max(right for _, right in spans)


def _atom_spans(
    atoms: Sequence[DrawnAtom], bonds: Sequence[DrawnBond], *, bond_length: float
) -> list[tuple[float, float]]:
    """Estimate each atom's horizontal ink without fonts, erring on the wide side.

    A label runs right from an unbonded atom and otherwise away from its
    neighbours.
    """
    neighbors: list[list[float]] = [[] for _ in atoms]
    for bond in bonds:
        neighbors[bond.a].append(atoms[bond.b].x)
        neighbors[bond.b].append(atoms[bond.a].x)
    spans = []
    for atom, xs in zip(atoms, neighbors, strict=True):
        left = right = 0.0
        if atom.element != "C" or atom.explicit_label or atom.isotope:
            label = f"{atom.isotope or ''}{atom.element}"
            digits = sum(character.isdigit() for character in label)
            width = digits * _DIGIT_WIDTH + (len(label) - digits) * _LETTER_WIDTH
            left = right = _LETTER_WIDTH / 2.0
            lean = atom.x - sum(xs) / len(xs) if xs else math.inf
            if lean > -0.05 * bond_length:
                right = width - left
            if lean < 0.05 * bond_length:
                left = width - _LETTER_WIDTH / 2.0
        if atom.formal_charge or atom.radical_electrons:
            left += _MARK_WIDTH
            right += _MARK_WIDTH
        spans.append((atom.x - left * bond_length, atom.x + right * bond_length))
    return spans


def _implied_carbon_hydrogens(valence: int, charge: int, radicals: int) -> int:
    """Hydrogens a reader infers on an unlabelled or bare ``C`` carbon."""
    return max(0, 4 - valence - radicals - abs(charge))


def _drawn_atom(
    atom: Chem.Atom, *, x: float, y: float, valence: int, entry: str
) -> DrawnAtom:
    label, isotope, explicit = _atom_label(atom, valence=valence, entry=entry)
    return DrawnAtom(
        label,
        x,
        y,
        explicit_label=explicit,
        isotope=isotope,
        formal_charge=atom.GetFormalCharge(),
        radical_electrons=atom.GetNumRadicalElectrons(),
    )


def _atom_label(atom: Chem.Atom, *, valence: int, entry: str) -> tuple[str, int, bool]:
    """Label text, isotope mass and explicit flag for one input atom.

    Heteroatom labels carry their hydrogens (``NH2``) and keep
    ``explicit_label`` false so that the renderer orients them. A carbon is an
    unlabelled vertex unless it is isolated, terminal and charged or radical,
    isotopic, or carries a hydrogen count a reader would not infer.
    """
    symbol = atom.GetSymbol()
    hydrogens = atom.GetTotalNumHs()
    isotope = atom.GetIsotope()
    charge = atom.GetFormalCharge()
    radicals = atom.GetNumRadicalElectrons()
    if symbol == "C" and not isotope:
        degree = atom.GetDegree()
        if (
            degree
            and hydrogens == _implied_carbon_hydrogens(valence, charge, radicals)
            and not (degree == 1 and (charge or radicals))
        ):
            return "C", 0, False
        if hydrogens:
            return "C" + hydride_hydrogen_text(hydrogens), 0, False
        return "C", 0, True
    if not isotope:
        label = symbol + (hydride_hydrogen_text(hydrogens) if hydrogens else "")
        alias = ATOM_ALIAS_DEFINITIONS.get(label)
        if (
            alias is not None
            and alias.terminal_hydrogens is not None
            and not (
                atom.GetDegree() == 1 and valence == 1 and not (charge or radicals)
            )
        ):
            # Documents reserve "OH", "NH2" and "SH" for neutral groups on one
            # single bond. A terminal atom keeps its meaning with the
            # hydrogens-first spelling, which the renderer turns to face the
            # bond; between two bonds that spelling would cover one of them.
            if atom.GetDegree() > 1:
                raise ValueError(
                    f"{entry} atom {atom.GetIdx()}: a charged or radical {label} "
                    "between two or more bonds cannot be labelled without "
                    "hiding a bond; compose this molecule with explicit atoms"
                )
            label = hydride_display_text(symbol, hydrogens, face_left=True)
        return label, 0, False
    # An isotope label shows one element symbol. Hydrogens on a bonded carbon
    # follow from valence; any other hydrogens would silently disappear.
    expected = (
        _implied_carbon_hydrogens(valence, charge, radicals)
        if symbol == "C" and atom.GetDegree()
        else 0
    )
    if hydrogens != expected:
        raise ValueError(
            f"{entry} atom {atom.GetIdx()}: the isotope label {isotope}{symbol} "
            f"cannot show its {hydrogens} hydrogen(s); remove the isotope, or "
            "put the isotope on an atom whose label needs no hydrogens"
        )
    return symbol, isotope, True


def _drawn_label(atom: DrawnAtom, index: int) -> tuple[str, int, int | None]:
    """Element, isotope mass and hydrogen count read from a drawn label.

    ``None`` hydrogens means a carbon whose hydrogens are implied by valence.
    """
    label = atom.element
    if atom.isotope:
        label, _ = isotope_input(label, {"isotope": atom.isotope})
    isotope = parse_isotope_label(label)
    if isotope is not None:
        symbol, mass = isotope
        return symbol, mass, None if symbol == "C" else 0
    split = split_hydride_label(label)
    if split is None and (reversed_hydride := _HYDROGENS_FIRST.fullmatch(label)):
        split = reversed_hydride[2], int(reversed_hydride[1] or "1")
    if split is None or split[0] not in ATOMIC_NUMBERS:
        raise ValueError(f"drawn atom {index} label {label!r} is not an element")
    symbol, hydrogens = split
    if symbol == "C" and label == "C":
        return symbol, 0, None
    return symbol, 0, hydrogens


class _StereoEnd(NamedTuple):
    atom: int
    substituent: int
    position: tuple[float, float]


def _read_drawn_double_bond_stereo(expected: Chem.Mol, drawn: Chem.Mol) -> None:
    """Check each written cis/trans against the drawn coordinates and set it.

    RDKit's own reading and SMILES text both keep directions on the single
    bonds. Conjugated double bonds share them, so in a ring a conflict is
    dropped silently. ``expected`` only names the bonds and substituents to
    look at. A connectivity difference is left to the SMILES comparison.
    """
    from rdkit import Chem

    conformer = drawn.GetConformer()

    def side(end: _StereoEnd, far: _StereoEnd, limit: float) -> int:
        """Return the substituent's side of end-far, or 0 when it is unclear."""
        ax, ay = end.position
        dx, dy = far.position[0] - ax, far.position[1] - ay
        occupied: set[int] = set()
        result = 0
        for near in drawn.GetAtomWithIdx(end.atom).GetNeighbors():
            index = near.GetIdx()
            if index == far.atom:
                continue
            point = _xy(conformer, index)
            cross = dx * (point[1] - ay) - dy * (point[0] - ax)
            if abs(cross) <= limit * math.dist(end.position, point):
                return 0
            direction = 1 if cross > 0 else -1
            if direction in occupied:
                return 0
            occupied.add(direction)
            if index == end.substituent:
                result = direction
        return result

    trans = (Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOTRANS)
    for bond in expected.GetBonds():
        if bond.GetStereo() == Chem.BondStereo.STEREONONE:
            continue
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        shown = drawn.GetBondBetweenAtoms(a, b)
        if shown is None or shown.GetBondType() != Chem.BondType.DOUBLE:
            continue
        first, second = bond.GetStereoAtoms()
        start = _StereoEnd(a, first, _xy(conformer, a))
        finish = _StereoEnd(b, second, _xy(conformer, b))
        limit = _AXIS_SINE * math.dist(start.position, finish.position)
        # The two ends view the axis from opposite directions.
        geometry = side(start, finish, limit) * side(finish, start, limit)
        if not geometry:
            raise ValueError(f"double bond {a}-{b} is drawn without clear geometry")
        if (geometry > 0) != (bond.GetStereo() in trans):
            raise ValueError(f"double bond {a}-{b} is drawn with the other geometry")
        if shown.GetBeginAtomIdx() == a:
            shown.SetStereoAtoms(first, second)
        else:
            shown.SetStereoAtoms(second, first)
        shown.SetStereo(
            Chem.BondStereo.STEREOTRANS if geometry > 0 else Chem.BondStereo.STEREOCIS
        )


def _add_drawn_bonds(molecule: Chem.RWMol, bonds: Sequence[DrawnBond]) -> list[int]:
    """Validate and add drawn bonds, returning bond-order sums for hydrogen counts."""
    from rdkit import Chem

    atom_count = molecule.GetNumAtoms()
    valences = [0] * atom_count
    bond_types = _drawn_bond_types()
    for drawn_bond in bonds:
        a, b = drawn_bond.a, drawn_bond.b
        if not (0 <= a < atom_count and 0 <= b < atom_count) or a == b:
            raise ValueError("drawn bond endpoints are outside the molecule")
        if drawn_bond.order not in (1, 2, 3):
            raise ValueError(f"drawn bond order {drawn_bond.order} is not 1, 2 or 3")
        if drawn_bond.style in _STEREO_BOND_STYLES and drawn_bond.order != 1:
            raise ValueError("drawn wedge or hash bond is not a single bond")
        if (
            drawn_bond.style not in _PLAIN_BOND_STYLES
            and drawn_bond.style not in _STEREO_BOND_STYLES
        ):
            raise ValueError(
                f"drawn bond style {drawn_bond.style!r} has no SMILES form"
            )
        if molecule.GetBondBetweenAtoms(a, b) is not None:
            raise ValueError("drawn structure repeats a bond")
        bond_type = bond_types[drawn_bond.order - 1]
        count = molecule.AddBond(a, b, bond_type)
        if drawn_bond.style == "wedge":
            molecule.GetBondWithIdx(count - 1).SetBondDir(Chem.BondDir.BEGINWEDGE)
        elif drawn_bond.style == "hash":
            molecule.GetBondWithIdx(count - 1).SetBondDir(Chem.BondDir.BEGINDASH)
        valences[a] += drawn_bond.order
        valences[b] += drawn_bond.order
    return valences


def _rebuilt_canonical_smiles(
    parsed: ParsedSmiles,
    atoms: Sequence[DrawnAtom],
    bonds: Sequence[DrawnBond],
) -> str:
    from rdkit import Chem
    from rdkit.Geometry import Point3D

    if len(atoms) != parsed.atom_count:
        raise ValueError(
            f"drawn structure has {len(atoms)} atoms; SMILES "
            f"{parsed.smiles!r} has {parsed.atom_count}"
        )
    molecule = Chem.RWMol()
    implied: list[int] = []
    for index, drawn in enumerate(atoms):
        symbol, mass, hydrogens = _drawn_label(drawn, index)
        atom = Chem.Atom(symbol)
        atom.SetIsotope(mass)
        atom.SetFormalCharge(drawn.formal_charge)
        atom.SetNumRadicalElectrons(drawn.radical_electrons)
        atom.SetNoImplicit(True)
        if hydrogens is None:
            implied.append(index)
        else:
            atom.SetNumExplicitHs(hydrogens)
        molecule.AddAtom(atom)
    valences = _add_drawn_bonds(molecule, bonds)
    for index in implied:
        drawn = atoms[index]
        molecule.GetAtomWithIdx(index).SetNumExplicitHs(
            _implied_carbon_hydrogens(
                valences[index], drawn.formal_charge, drawn.radical_electrons
            )
        )
    conformer = Chem.Conformer(len(atoms))
    for index, drawn in enumerate(atoms):
        # The canvas y axis points down; RDKit's points up.
        conformer.SetAtomPosition(index, Point3D(drawn.x, -drawn.y, 0.0))
    rebuilt = molecule.GetMol()
    rebuilt.AddConformer(conformer, assignId=True)
    try:
        Chem.SanitizeMol(rebuilt)
    except Exception as exc:  # RDKit raises several sanitization types.
        raise ValueError(f"drawn structure is not valid: {exc}") from exc
    Chem.AssignChiralTypesFromBondDirs(rebuilt)
    for bond in rebuilt.GetBonds():
        bond.SetBondDir(Chem.BondDir.NONE)
    # Mark stereo as assigned: writing SMILES would otherwise clear the double
    # bonds set next. The round trip there drops what is no stereocentre.
    Chem.AssignStereochemistry(rebuilt, cleanIt=False, force=True)
    _read_drawn_double_bond_stereo(parsed.molecule, rebuilt)
    for index in parsed.unspecified_atoms:
        rebuilt.GetAtomWithIdx(index).SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    return _canonical_smiles(rebuilt)


__all__ = [
    "MAX_MOLECULE_ATOMS",
    "MAX_SMILES_CHARS",
    "DrawnAtom",
    "DrawnBond",
    "MoleculeDepiction",
    "ParsedSmiles",
    "depiction_candidates",
    "drawn_atom_bounds",
    "drawn_span",
    "parse_smiles",
    "verify_depiction",
]

"""Named chemical structures offered as insertable templates.

Each template is a complete, neutral molecule: no attachment points, charges
or reaction context. Coordinates are in bond-length units with y pointing
down, as on the canvas, so every bond is exactly one unit long. Aromatic rings
are stored as one Kekulé structure with explicit single and double bonds.
Hydrogens are implicit, except the N–H of a secondary ring nitrogen (two single
bonds), which is an explicit atom pointing out of the ring; the formula records
the full molecule either way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True, slots=True)
class TemplateAtom:
    element: str
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class TemplateBond:
    a: int
    b: int
    order: int = 1


@dataclass(frozen=True, slots=True)
class StructureTemplate:
    key: str
    name: str
    category: str
    formula: str
    atoms: tuple[TemplateAtom, ...]
    bonds: tuple[TemplateBond, ...]

    def bounds(self) -> tuple[float, float, float, float]:
        xs = [atom.x for atom in self.atoms]
        ys = [atom.y for atom in self.atoms]
        return min(xs), min(ys), max(xs), max(ys)


AROMATIC_HETEROCYCLES = "Aromatic heterocycles"
SATURATED_HETEROCYCLES = "Saturated heterocycles"
LIGANDS = "Ligands"
PROTECTING_GROUP_REAGENTS = "Protecting group reagents"
TEMPLATE_CATEGORIES = (
    AROMATIC_HETEROCYCLES,
    SATURATED_HETEROCYCLES,
    LIGANDS,
    PROTECTING_GROUP_REAGENTS,
)

# Bond orders around a ring, starting with the bond from vertex 0 to vertex 1.
_KEKULE_6 = (2, 1, 2, 1, 2, 1)
_KEKULE_5 = (1, 2, 1, 2, 1)
_SATURATED_6 = (1,) * 6
_SATURATED_5 = (1,) * 5
_CARBON_6 = ("C",) * 6


def _ring_radius(size: int) -> float:
    return 0.5 / math.sin(math.pi / size)


class _Graph:
    def __init__(self) -> None:
        self.atoms: list[TemplateAtom] = []
        self.bonds: list[TemplateBond] = []

    def atom(self, element: str, x: float, y: float) -> int:
        self.atoms.append(TemplateAtom(element, x, y))
        return len(self.atoms) - 1

    def bond(self, a: int, b: int, order: int = 1) -> None:
        self.bonds.append(TemplateBond(a, b, order))

    def branch(self, origin: int, element: str, angle: float, order: int = 1) -> int:
        """Add ``element`` one bond length from ``origin`` at ``angle`` degrees."""
        start = self.atoms[origin]
        radians = math.radians(angle)
        atom_id = self.atom(
            element, start.x + math.cos(radians), start.y + math.sin(radians)
        )
        self.bond(origin, atom_id, order)
        return atom_id

    def radial_hydrogen(
        self, origin: int, *, center: tuple[float, float] = (0.0, 0.0)
    ) -> int:
        """Add a hydrogen on ``origin`` pointing directly away from ``center``."""
        start = self.atoms[origin]
        angle = math.degrees(math.atan2(start.y - center[1], start.x - center[0]))
        return self.branch(origin, "H", angle)

    def ring(
        self,
        elements: Sequence[str],
        orders: Sequence[int],
        *,
        center: tuple[float, float] = (0.0, 0.0),
        first_angle: float = -90.0,
    ) -> list[int]:
        """Regular polygon; vertex ``i`` sits ``i`` steps clockwise on screen."""
        size = len(elements)
        radius = _ring_radius(size)
        atom_ids: list[int] = []
        for index, element in enumerate(elements):
            radians = math.radians(first_angle + 360.0 * index / size)
            atom_ids.append(
                self.atom(
                    element,
                    center[0] + radius * math.cos(radians),
                    center[1] + radius * math.sin(radians),
                )
            )
        for index, order in enumerate(orders):
            self.bond(atom_ids[index], atom_ids[(index + 1) % size], order)
        return atom_ids

    def ring_from(
        self,
        origin: int,
        angle: float,
        elements: Sequence[str],
        orders: Sequence[int],
    ) -> list[int]:
        """Ring whose vertex 0 is bonded to ``origin`` along ``angle``."""
        start = self.atoms[origin]
        reach = 1.0 + _ring_radius(len(elements))
        radians = math.radians(angle)
        atom_ids = self.ring(
            elements,
            orders,
            center=(
                start.x + reach * math.cos(radians),
                start.y + reach * math.sin(radians),
            ),
            first_angle=angle + 180.0,
        )
        self.bond(origin, atom_ids[0])
        return atom_ids

    def tert_butyl(self, origin: int, angle: float) -> int:
        """Quaternary carbon drawn as a cross: one straight and two side methyls."""
        quaternary = self.branch(origin, "C", angle)
        for turn in (0.0, 90.0, -90.0):
            self.branch(quaternary, "C", angle + turn)
        return quaternary

    def template(
        self, key: str, name: str, category: str, formula: str
    ) -> StructureTemplate:
        return StructureTemplate(
            key, name, category, formula, tuple(self.atoms), tuple(self.bonds)
        )


def _ring_template(
    key: str,
    name: str,
    category: str,
    formula: str,
    elements: Sequence[str],
    orders: Sequence[int],
) -> StructureTemplate:
    graph = _Graph()
    # Six-membered rings stand on a vertex; five-membered rings put vertex 0
    # (the first heteroatom) at the bottom, the usual depiction of furan.
    ring = graph.ring(
        elements, orders, first_angle=-90.0 if len(elements) == 6 else 90.0
    )
    for index, element in enumerate(elements):
        # Bond ``i`` joins vertex ``i`` to ``i + 1``, so vertex ``i`` sits
        # between bonds ``i - 1`` and ``i``. Only N with two single bonds is N–H.
        if element == "N" and orders[index - 1] == 1 and orders[index] == 1:
            graph.radial_hydrogen(ring[index])
    return graph.template(key, name, category, formula)


def _aromatic_heterocycles() -> list[StructureTemplate]:
    category = AROMATIC_HETEROCYCLES
    return [
        _ring_template(
            "pyridine", "Pyridine", category, "C5H5N", ("N", *("C",) * 5), _KEKULE_6
        ),
        _ring_template(
            "pyrimidine",
            "Pyrimidine",
            category,
            "C4H4N2",
            ("N", "C", "N", "C", "C", "C"),
            _KEKULE_6,
        ),
        _ring_template(
            "pyrazine",
            "Pyrazine",
            category,
            "C4H4N2",
            ("N", "C", "C", "N", "C", "C"),
            _KEKULE_6,
        ),
        _ring_template(
            "pyrrole", "Pyrrole", category, "C4H5N", ("N", *("C",) * 4), _KEKULE_5
        ),
        _ring_template(
            "furan", "Furan", category, "C4H4O", ("O", *("C",) * 4), _KEKULE_5
        ),
        _ring_template(
            "thiophene", "Thiophene", category, "C4H4S", ("S", *("C",) * 4), _KEKULE_5
        ),
        # 1H-imidazole: N1 carries the hydrogen, C2=N3 and C4=C5.
        _ring_template(
            "imidazole",
            "Imidazole",
            category,
            "C3H4N2",
            ("N", "C", "N", "C", "C"),
            _KEKULE_5,
        ),
        _ring_template(
            "oxazole",
            "Oxazole",
            category,
            "C3H3NO",
            ("O", "C", "N", "C", "C"),
            _KEKULE_5,
        ),
        _ring_template(
            "thiazole",
            "Thiazole",
            category,
            "C3H3NS",
            ("S", "C", "N", "C", "C"),
            _KEKULE_5,
        ),
    ]


def _saturated_heterocycles() -> list[StructureTemplate]:
    category = SATURATED_HETEROCYCLES
    return [
        _ring_template(
            "piperidine",
            "Piperidine",
            category,
            "C5H11N",
            ("N", *("C",) * 5),
            _SATURATED_6,
        ),
        _ring_template(
            "piperazine",
            "Piperazine",
            category,
            "C4H10N2",
            ("N", "C", "C", "N", "C", "C"),
            _SATURATED_6,
        ),
        _ring_template(
            "morpholine",
            "Morpholine",
            category,
            "C4H9NO",
            ("N", "C", "C", "O", "C", "C"),
            _SATURATED_6,
        ),
        _ring_template(
            "tetrahydropyran",
            "Tetrahydropyran",
            category,
            "C5H10O",
            ("O", *("C",) * 5),
            _SATURATED_6,
        ),
        _ring_template(
            "1,4-dioxane",
            "1,4-Dioxane",
            category,
            "C4H8O2",
            ("O", "C", "C", "O", "C", "C"),
            _SATURATED_6,
        ),
        _ring_template(
            "pyrrolidine",
            "Pyrrolidine",
            category,
            "C4H9N",
            ("N", *("C",) * 4),
            _SATURATED_5,
        ),
        _ring_template(
            "tetrahydrofuran",
            "Tetrahydrofuran (THF)",
            category,
            "C4H8O",
            ("O", *("C",) * 4),
            _SATURATED_5,
        ),
    ]


def _triaryl_phosphine(
    key: str, name: str, formula: str, orders: Sequence[int]
) -> StructureTemplate:
    graph = _Graph()
    phosphorus = graph.atom("P", 0.0, 0.0)
    for angle in (-90.0, 30.0, 150.0):
        graph.ring_from(phosphorus, angle, _CARBON_6, orders)
    return graph.template(key, name, LIGANDS, formula)


def _bipyridine() -> StructureTemplate:
    """2,2'-Bipyridine drawn cisoid, both nitrogens below the C2–C2' bond."""
    graph = _Graph()
    # Left ring from C2 (pointing right) clockwise: C2, N1, C6, C5, C4, C3.
    left = graph.ring(
        ("C", "N", "C", "C", "C", "C"),
        (2, 1, 2, 1, 2, 1),
        center=(-1.5, 0.0),
        first_angle=0.0,
    )
    # Right ring from C2' (pointing left) clockwise: C2', C3', C4', C5', C6', N1'.
    right = graph.ring(
        ("C", "C", "C", "C", "C", "N"),
        (1, 2, 1, 2, 1, 2),
        center=(1.5, 0.0),
        first_angle=180.0,
    )
    graph.bond(left[0], right[0])
    return graph.template("bipyridine", "2,2'-Bipyridine (bpy)", LIGANDS, "C10H8N2")


def _tmeda() -> StructureTemplate:
    graph = _Graph()
    first_nitrogen = graph.atom("N", 0.0, 0.0)
    graph.branch(first_nitrogen, "C", 150.0)
    graph.branch(first_nitrogen, "C", -90.0)
    bridge = graph.branch(first_nitrogen, "C", 30.0)
    bridge = graph.branch(bridge, "C", -30.0)
    second_nitrogen = graph.branch(bridge, "N", 30.0)
    graph.branch(second_nitrogen, "C", -30.0)
    graph.branch(second_nitrogen, "C", 90.0)
    return graph.template(
        "tmeda",
        "N,N,N',N'-Tetramethylethylenediamine (TMEDA)",
        LIGANDS,
        "C6H16N2",
    )


def _ligands() -> list[StructureTemplate]:
    return [
        _triaryl_phosphine("pph3", "Triphenylphosphine (PPh3)", "C18H15P", _KEKULE_6),
        _triaryl_phosphine(
            "pcy3", "Tricyclohexylphosphine (PCy3)", "C18H33P", _SATURATED_6
        ),
        _bipyridine(),
        _tmeda(),
    ]


def _mirrored(angle: float, mirror: bool) -> float:
    return 180.0 - angle if mirror else angle


def _dicarbonyl_anhydride(
    key: str, name: str, formula: str, *, tert_butoxy: bool
) -> StructureTemplate:
    """R–C(=O)–O–C(=O)–R around a central oxygen, carbonyls pointing up."""
    graph = _Graph()
    bridge = graph.atom("O", 0.0, 0.0)
    # Build the right half, then its mirror image through the vertical axis.
    for mirror in (False, True):
        carbonyl = graph.branch(bridge, "C", _mirrored(-30.0, mirror))
        graph.branch(carbonyl, "O", -90.0, order=2)
        if tert_butoxy:
            ether = graph.branch(carbonyl, "O", _mirrored(30.0, mirror))
            graph.tert_butyl(ether, _mirrored(-30.0, mirror))
        else:
            graph.branch(carbonyl, "C", _mirrored(30.0, mirror))
    return graph.template(key, name, PROTECTING_GROUP_REAGENTS, formula)


def _silyl_chloride(
    key: str, name: str, formula: str, *, tert_butyl: bool
) -> StructureTemplate:
    graph = _Graph()
    silicon = graph.atom("Si", 0.0, 0.0)
    graph.branch(silicon, "Cl", 180.0)
    graph.branch(silicon, "C", -90.0)
    graph.branch(silicon, "C", 90.0)
    if tert_butyl:
        graph.tert_butyl(silicon, 0.0)
    else:
        graph.branch(silicon, "C", 0.0)
    return graph.template(key, name, PROTECTING_GROUP_REAGENTS, formula)


def _tosyl_chloride() -> StructureTemplate:
    graph = _Graph()
    sulfur = graph.atom("S", 0.0, 0.0)
    graph.branch(sulfur, "Cl", -90.0)
    graph.branch(sulfur, "O", 180.0, order=2)
    graph.branch(sulfur, "O", 0.0, order=2)
    ring = graph.ring_from(sulfur, 90.0, _CARBON_6, _KEKULE_6)
    graph.branch(ring[3], "C", 90.0)
    return graph.template(
        "tscl",
        "p-Toluenesulfonyl chloride (TsCl)",
        PROTECTING_GROUP_REAGENTS,
        "C7H7ClO2S",
    )


def _benzene_with_top_substituent(graph: _Graph) -> list[int]:
    """Benzene standing on vertex 0 at the top; substituents grow upwards."""
    return graph.ring(_CARBON_6, _KEKULE_6, first_angle=-90.0)


def _benzyl_bromide() -> StructureTemplate:
    graph = _Graph()
    ring = _benzene_with_top_substituent(graph)
    methylene = graph.branch(ring[0], "C", -90.0)
    graph.branch(methylene, "Br", -30.0)
    return graph.template(
        "bnbr", "Benzyl bromide (BnBr)", PROTECTING_GROUP_REAGENTS, "C7H7Br"
    )


def _methoxybenzyl_chloride() -> StructureTemplate:
    graph = _Graph()
    ring = _benzene_with_top_substituent(graph)
    methylene = graph.branch(ring[0], "C", -90.0)
    graph.branch(methylene, "Cl", -30.0)
    oxygen = graph.branch(ring[3], "O", 90.0)
    graph.branch(oxygen, "C", 30.0)
    return graph.template(
        "pmbcl",
        "4-Methoxybenzyl chloride (PMBCl)",
        PROTECTING_GROUP_REAGENTS,
        "C8H9ClO",
    )


def _benzyl_chloroformate() -> StructureTemplate:
    graph = _Graph()
    ring = _benzene_with_top_substituent(graph)
    methylene = graph.branch(ring[0], "C", -90.0)
    oxygen = graph.branch(methylene, "O", -30.0)
    carbonyl = graph.branch(oxygen, "C", -90.0)
    graph.branch(carbonyl, "O", -150.0, order=2)
    graph.branch(carbonyl, "Cl", -30.0)
    return graph.template(
        "cbzcl",
        "Benzyl chloroformate (CbzCl)",
        PROTECTING_GROUP_REAGENTS,
        "C8H7ClO2",
    )


def _benzoyl_chloride() -> StructureTemplate:
    graph = _Graph()
    ring = _benzene_with_top_substituent(graph)
    carbonyl = graph.branch(ring[0], "C", -90.0)
    graph.branch(carbonyl, "O", -150.0, order=2)
    graph.branch(carbonyl, "Cl", -30.0)
    return graph.template(
        "bzcl", "Benzoyl chloride (BzCl)", PROTECTING_GROUP_REAGENTS, "C7H5ClO"
    )


def _chloromethyl_methyl_ether() -> StructureTemplate:
    graph = _Graph()
    methyl = graph.atom("C", 0.0, 0.0)
    oxygen = graph.branch(methyl, "O", -30.0)
    methylene = graph.branch(oxygen, "C", 30.0)
    graph.branch(methylene, "Cl", -30.0)
    return graph.template(
        "momcl",
        "Chloromethyl methyl ether (MOMCl)",
        PROTECTING_GROUP_REAGENTS,
        "C2H5ClO",
    )


def _dihydropyran() -> StructureTemplate:
    # O1, C2, C3, C4, C5, C6 clockwise from the top; the enol ether is C5=C6.
    return _ring_template(
        "dhp",
        "3,4-Dihydro-2H-pyran (DHP)",
        PROTECTING_GROUP_REAGENTS,
        "C5H8O",
        ("O", *("C",) * 5),
        (1, 1, 1, 1, 2, 1),
    )


def _protecting_group_reagents() -> list[StructureTemplate]:
    return [
        _dicarbonyl_anhydride(
            "boc2o", "Di-tert-butyl dicarbonate (Boc2O)", "C10H18O5", tert_butoxy=True
        ),
        _benzyl_chloroformate(),
        _dicarbonyl_anhydride(
            "ac2o", "Acetic anhydride (Ac2O)", "C4H6O3", tert_butoxy=False
        ),
        _benzoyl_chloride(),
        _benzyl_bromide(),
        _methoxybenzyl_chloride(),
        _chloromethyl_methyl_ether(),
        _dihydropyran(),
        _silyl_chloride(
            "tmscl", "Chlorotrimethylsilane (TMSCl)", "C3H9ClSi", tert_butyl=False
        ),
        _silyl_chloride(
            "tbscl",
            "tert-Butyldimethylsilyl chloride (TBSCl)",
            "C6H15ClSi",
            tert_butyl=True,
        ),
        _tosyl_chloride(),
    ]


STRUCTURE_TEMPLATES: tuple[StructureTemplate, ...] = (
    *_aromatic_heterocycles(),
    *_saturated_heterocycles(),
    *_ligands(),
    *_protecting_group_reagents(),
)


def structure_template(key: str) -> StructureTemplate:
    for template in STRUCTURE_TEMPLATES:
        if template.key == key:
            return template
    raise KeyError(key)


def templates_in_category(category: str) -> tuple[StructureTemplate, ...]:
    return tuple(
        template for template in STRUCTURE_TEMPLATES if template.category == category
    )


__all__ = [
    "AROMATIC_HETEROCYCLES",
    "LIGANDS",
    "PROTECTING_GROUP_REAGENTS",
    "SATURATED_HETEROCYCLES",
    "STRUCTURE_TEMPLATES",
    "TEMPLATE_CATEGORIES",
    "StructureTemplate",
    "TemplateAtom",
    "TemplateBond",
    "structure_template",
    "templates_in_category",
]

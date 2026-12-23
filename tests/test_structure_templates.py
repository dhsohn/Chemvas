from __future__ import annotations

import math
from collections import Counter

import pytest

from chemvas.domain.structure_templates import (
    STRUCTURE_TEMPLATES,
    TEMPLATE_CATEGORIES,
    StructureTemplate,
    structure_template,
    templates_in_category,
)

# Expected molecular formula and smallest-set ring count, written out
# independently of the template module so a wrong graph cannot vouch for itself.
EXPECTED = {
    "pyridine": ("C5H5N", 1),
    "pyrimidine": ("C4H4N2", 1),
    "pyrazine": ("C4H4N2", 1),
    "pyrrole": ("C4H5N", 1),
    "furan": ("C4H4O", 1),
    "thiophene": ("C4H4S", 1),
    "imidazole": ("C3H4N2", 1),
    "oxazole": ("C3H3NO", 1),
    "thiazole": ("C3H3NS", 1),
    "piperidine": ("C5H11N", 1),
    "piperazine": ("C4H10N2", 1),
    "morpholine": ("C4H9NO", 1),
    "tetrahydropyran": ("C5H10O", 1),
    "1,4-dioxane": ("C4H8O2", 1),
    "pyrrolidine": ("C4H9N", 1),
    "tetrahydrofuran": ("C4H8O", 1),
    "pph3": ("C18H15P", 3),
    "pcy3": ("C18H33P", 3),
    "bipyridine": ("C10H8N2", 2),
    "tmeda": ("C6H16N2", 0),
    "boc2o": ("C10H18O5", 0),
    "cbzcl": ("C8H7ClO2", 1),
    "ac2o": ("C4H6O3", 0),
    "bzcl": ("C7H5ClO", 1),
    "bnbr": ("C7H7Br", 1),
    "pmbcl": ("C8H9ClO", 1),
    "momcl": ("C2H5ClO", 0),
    "dhp": ("C5H8O", 1),
    "tmscl": ("C3H9ClSi", 0),
    "tbscl": ("C6H15ClSi", 0),
    "tscl": ("C7H7ClO2S", 1),
}

# Neutral valences; the smallest one that fits the drawn bonds sets implicit H.
VALENCES = {
    "C": (4,),
    "N": (3,),
    "O": (2,),
    "S": (2, 4, 6),
    "P": (3, 5),
    "Si": (4,),
    "Cl": (1,),
    "Br": (1,),
    "H": (1,),
}

# Templates drawing N-H explicitly: ring nitrogens with two single bonds, as
# {key: ring positions of those nitrogens}. Every other nitrogen keeps its
# implicit hydrogens (none on pyridine-type N, which has a double bond).
NH_RING_NITROGENS = {
    "pyrrole": [0],
    "imidazole": [0],
    "piperidine": [0],
    "piperazine": [0, 3],
    "morpholine": [0],
    "pyrrolidine": [0],
}

TEMPLATE_IDS = [template.key for template in STRUCTURE_TEMPLATES]


def _bond_valence(template: StructureTemplate) -> Counter[int]:
    used: Counter[int] = Counter()
    for bond in template.bonds:
        used[bond.a] += bond.order
        used[bond.b] += bond.order
    return used


def _hill_formula(template: StructureTemplate) -> str:
    used = _bond_valence(template)
    counts: Counter[str] = Counter()
    for atom_id, atom in enumerate(template.atoms):
        counts[atom.element] += 1
        valence = next(v for v in VALENCES[atom.element] if v >= used[atom_id])
        counts["H"] += valence - used[atom_id]
    order = ["C", "H", *sorted(element for element in counts if element not in "CH")]
    return "".join(
        element + (str(counts[element]) if counts[element] > 1 else "")
        for element in order
        if counts[element]
    )


def _components(template: StructureTemplate) -> int:
    parent = list(range(len(template.atoms)))

    def find(atom_id: int) -> int:
        while parent[atom_id] != atom_id:
            parent[atom_id] = parent[parent[atom_id]]
            atom_id = parent[atom_id]
        return atom_id

    for bond in template.bonds:
        parent[find(bond.a)] = find(bond.b)
    return len({find(atom_id) for atom_id in range(len(template.atoms))})


def test_library_lists_every_expected_template_once_in_known_categories():
    assert sorted(TEMPLATE_IDS) == sorted(EXPECTED)
    assert len(set(TEMPLATE_IDS)) == len(TEMPLATE_IDS)
    names = {template.name for template in STRUCTURE_TEMPLATES}
    assert len(names) == len(STRUCTURE_TEMPLATES)
    categorized = [
        template
        for category in TEMPLATE_CATEGORIES
        for template in templates_in_category(category)
    ]
    assert all(templates_in_category(c) for c in TEMPLATE_CATEGORIES)
    assert sorted(t.key for t in categorized) == sorted(TEMPLATE_IDS)
    assert structure_template("pyridine").name == "Pyridine"
    with pytest.raises(KeyError):
        structure_template("unknown")


@pytest.mark.parametrize("template", STRUCTURE_TEMPLATES, ids=TEMPLATE_IDS)
def test_graph_matches_formula_valence_and_ring_count(template):
    formula, rings = EXPECTED[template.key]
    assert template.formula == formula
    assert _hill_formula(template) == formula
    used = _bond_valence(template)
    for atom_id, atom in enumerate(template.atoms):
        assert atom.element in VALENCES
        assert used[atom_id] <= max(VALENCES[atom.element])
    assert _components(template) == 1
    # Cycle rank of a connected graph: bonds - atoms + 1.
    assert len(template.bonds) - len(template.atoms) + 1 == rings


@pytest.mark.parametrize("template", STRUCTURE_TEMPLATES, ids=TEMPLATE_IDS)
def test_geometry_uses_unit_bonds_without_crowding(template):
    pairs = set()
    for bond in template.bonds:
        assert bond.order in (1, 2)
        assert 0 <= bond.a < len(template.atoms)
        assert 0 <= bond.b < len(template.atoms)
        pair = (min(bond.a, bond.b), max(bond.a, bond.b))
        assert bond.a != bond.b
        assert pair not in pairs
        pairs.add(pair)
        a, b = template.atoms[bond.a], template.atoms[bond.b]
        assert math.dist((a.x, a.y), (b.x, b.y)) == pytest.approx(1.0)
    for first in range(len(template.atoms)):
        for second in range(first + 1, len(template.atoms)):
            if (first, second) in pairs:
                continue
            a, b = template.atoms[first], template.atoms[second]
            # The tert-butyl cross beside the silyl cross of TBSCl forms a
            # one-bond square, as usually drawn; nothing comes any closer.
            assert math.dist((a.x, a.y), (b.x, b.y)) > 0.99


def _ring_bond_orders(template: StructureTemplate, ring: list[int]) -> list[int]:
    orders = {
        (min(bond.a, bond.b), max(bond.a, bond.b)): bond.order
        for bond in template.bonds
    }
    return [
        orders[min(a, b), max(a, b)]
        for a, b in zip(ring, ring[1:] + ring[:1], strict=True)
    ]


def _neighbor_ids(template: StructureTemplate, atom_id: int) -> list[int]:
    return [
        bond.b if bond.a == atom_id else bond.a
        for bond in template.bonds
        if atom_id in (bond.a, bond.b)
    ]


def _heavy_ring_center(template: StructureTemplate) -> tuple[float, float]:
    ring = [i for i, atom in enumerate(template.atoms) if atom.element != "H"]
    return (
        sum(template.atoms[i].x for i in ring) / len(ring),
        sum(template.atoms[i].y for i in ring) / len(ring),
    )


@pytest.mark.parametrize("template", STRUCTURE_TEMPLATES, ids=TEMPLATE_IDS)
def test_explicit_hydrogens_are_only_n_h_on_secondary_ring_nitrogens(template):
    hydrogens = [i for i, atom in enumerate(template.atoms) if atom.element == "H"]
    ring_nitrogens = NH_RING_NITROGENS.get(template.key, [])
    assert len(hydrogens) == len(ring_nitrogens)
    # Each hydrogen is a single-bonded leaf on a nitrogen, listed after all heavy
    # atoms so that heavy-atom indices match the ring vertex order.
    heavy = len(template.atoms) - len(hydrogens)
    assert hydrogens == list(range(heavy, len(template.atoms)))
    center = _heavy_ring_center(template)
    bonded_nitrogens = []
    for hydrogen in hydrogens:
        (parent,) = _neighbor_ids(template, hydrogen)
        assert template.atoms[parent].element == "N"
        (bond,) = [b for b in template.bonds if hydrogen in (b.a, b.b)]
        assert bond.order == 1
        bonded_nitrogens.append(parent)
        # Radially outward: parallel to the centre-to-nitrogen direction.
        n, h = template.atoms[parent], template.atoms[hydrogen]
        radial = (n.x - center[0], n.y - center[1])
        out = (h.x - n.x, h.y - n.y)
        cross = radial[0] * out[1] - radial[1] * out[0]
        dot = radial[0] * out[0] + radial[1] * out[1]
        assert cross == pytest.approx(0.0, abs=1e-9)
        assert dot > 0
    assert bonded_nitrogens == ring_nitrogens


def test_n_h_is_drawn_only_for_ring_nitrogens_with_two_single_bonds():
    for template in STRUCTURE_TEMPLATES:
        explicit = set(NH_RING_NITROGENS.get(template.key, []))
        for atom_id, atom in enumerate(template.atoms):
            if atom.element != "N":
                continue
            bonds = [b for b in template.bonds if atom_id in (b.a, b.b)]
            has_hydrogen = any(
                template.atoms[b.b if b.a == atom_id else b.a].element == "H"
                for b in bonds
            )
            assert has_hydrogen == (atom_id in explicit), template.key
    # Controls keep implicit hydrogens: a double bond on N (pyridine-type), a
    # tertiary N (TMEDA, bipyridine) or no hydrogen-bearing N at all.
    for key in ("pyridine", "pyrimidine", "pyrazine", "oxazole", "thiazole"):
        assert all(a.element != "H" for a in structure_template(key).atoms), key
    for key in ("bipyridine", "tmeda"):
        assert all(a.element != "H" for a in structure_template(key).atoms), key
    for template in STRUCTURE_TEMPLATES:
        if template.key not in NH_RING_NITROGENS:
            assert all(atom.element != "H" for atom in template.atoms), template.key


def test_heteroatom_positions_and_kekule_bonds():
    pyridine = structure_template("pyridine")
    assert [atom.element for atom in pyridine.atoms] == ["N", "C", "C", "C", "C", "C"]
    assert _ring_bond_orders(pyridine, list(range(6))) == [2, 1, 2, 1, 2, 1]
    for key, hetero in (("furan", "O"), ("thiophene", "S"), ("pyrrole", "N")):
        template = structure_template(key)
        # Pyrrole's N–H hydrogen follows the five ring atoms.
        expected = [hetero, *"CCCC", *("H" if key == "pyrrole" else "")]
        assert [atom.element for atom in template.atoms] == expected
        # Both double bonds are C=C; the heteroatom keeps two single bonds.
        assert _ring_bond_orders(template, list(range(5))) == [1, 2, 1, 2, 1]
    piperidine = structure_template("piperidine")
    assert {bond.order for bond in piperidine.bonds} == {1}
    dhp = structure_template("dhp")
    double = [bond for bond in dhp.bonds if bond.order == 2]
    assert len(double) == 1
    assert {dhp.atoms[double[0].a].element, dhp.atoms[double[0].b].element} == {"C"}


def test_ligands_and_reagents_bond_the_expected_centers():
    def neighbors(template: StructureTemplate, atom_id: int) -> list[str]:
        return sorted(
            template.atoms[bond.b if bond.a == atom_id else bond.a].element
            for bond in template.bonds
            if atom_id in (bond.a, bond.b)
        )

    def only(template: StructureTemplate, element: str) -> int:
        matches = [
            i for i, atom in enumerate(template.atoms) if atom.element == element
        ]
        assert len(matches) == 1
        return matches[0]

    pph3 = structure_template("pph3")
    assert neighbors(pph3, only(pph3, "P")) == ["C", "C", "C"]
    assert sum(bond.order == 2 for bond in pph3.bonds) == 9
    bipyridine = structure_template("bipyridine")
    nitrogens = [i for i, atom in enumerate(bipyridine.atoms) if atom.element == "N"]
    assert [neighbors(bipyridine, n) for n in nitrogens] == [["C", "C"], ["C", "C"]]
    # Cisoid drawing: both nitrogens on the same side of the inter-ring bond.
    first, second = (bipyridine.atoms[n] for n in nitrogens)
    assert first.y == pytest.approx(second.y)
    tbscl = structure_template("tbscl")
    assert neighbors(tbscl, only(tbscl, "Si")) == ["C", "C", "C", "Cl"]
    tscl = structure_template("tscl")
    sulfur = only(tscl, "S")
    assert neighbors(tscl, sulfur) == ["C", "Cl", "O", "O"]
    sulfur_orders = [bond.order for bond in tscl.bonds if sulfur in (bond.a, bond.b)]
    assert sorted(sulfur_orders) == [1, 1, 2, 2]

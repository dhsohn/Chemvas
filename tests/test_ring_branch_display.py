"""Display-only projection for inward ring branches and clean pivot joins."""

from __future__ import annotations

import math
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QGraphicsLineItem, QGraphicsScene

from chemvas.adapters.qt.renderer import Renderer
from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.features.graph import build_bond_adjacency_index
from chemvas.ui.canvas.molecule_scene_renderer import render_molecule
from chemvas.ui.scene.scene_render_context import SceneRenderState
from chemvas.ui.scene.scene_rendering import build_scene_render_context

pytestmark = pytest.mark.usefixtures("qt_application")


@pytest.fixture
def make_context(qt_application):
    scenes = []

    def build(model: MoleculeModel):
        state = SceneRenderState()
        state.graph_state.atom_neighbors, state.graph_state.atom_bond_ids = (
            build_bond_adjacency_index(model.atoms, model.bonds)
        )
        scene = QGraphicsScene()
        scenes.append(scene)
        return build_scene_render_context(
            scene_provider=lambda: scene,
            model_provider=lambda: model,
            renderer=Renderer(),
            state=state,
        )

    yield build
    for scene in scenes:
        scene.deleteLater()
        qt_application.sendPostedEvents(scene, QEvent.Type.DeferredDelete)


def _bond_line_coords(context, bond_id: int) -> list[tuple[float, float, float, float]]:
    coords = []
    for item in context.state.bond_graphics_state.bond_items[bond_id]:
        if isinstance(item, QGraphicsLineItem):
            line = item.line()
            coords.append((line.x1(), line.y1(), line.x2(), line.y2()))
    return coords


def _angle_diff_rad(a: float, b: float) -> float:
    diff = (a - b + math.pi) % (2.0 * math.pi) - math.pi
    return abs(diff)


def _max_pivot_corner_distance(context, bond_id: int, pivot_id: int) -> float:
    bond = context.model.bond_for_id(bond_id)
    assert bond is not None
    a = context.model.atoms[bond.a]
    b = context.model.atoms[bond.b]
    primitives = context.bonds.geometry_planner.primitives_for_bond(bond, a, b)
    assert primitives
    outline = primitives[0].outline
    assert outline is not None
    px, py = context.atom_labels.display_atom_coords(pivot_id)
    other_id = bond.b if bond.a == pivot_id else bond.a
    ox, oy = context.atom_labels.display_atom_coords(other_id)
    mid_dist = 0.5 * math.hypot(ox - px, oy - py)
    pivot_corners = [
        math.hypot(outline.at(i).x() - px, outline.at(i).y() - py)
        for i in range(outline.count())
        if math.hypot(outline.at(i).x() - px, outline.at(i).y() - py) < mid_dist
    ]
    assert pivot_corners
    return max(pivot_corners)


def _paclitaxel_core_model() -> MoleculeModel:
    """Zero-label bridged 6/8 ring core matching paclitaxel's atom 14 geometry."""
    scale = 20.0
    mol_coords = {
        1: (-1.3517, 3.4989),
        2: (-2.7229, 2.8907),
        3: (-4.2224, 2.8535),
        4: (-5.2565, 1.7669),
        6: (-5.2194, 0.2674),
        11: (-4.1328, -0.7667),
        12: (-2.6332, -0.7295),
        13: (-1.5992, 0.3571),
        14: (-1.6363, 1.8566),
        15: (-0.8963, 2.6617),
        16: (-0.1903, 2.2556),
        17: (-0.2983, 1.1239),
        18: (-0.1394, 2.6155),
    }
    atoms = {
        atom_id: Atom("C", x * scale, y * scale)
        for atom_id, (x, y) in mol_coords.items()
    }
    bonds = [
        # Smaller 6-membered ring: 14-13-17-18-1-2
        Bond(14, 13, 1, style="single"),
        Bond(13, 17, 1, style="single"),
        Bond(17, 18, 1, style="single"),
        Bond(18, 1, 1, style="single"),
        Bond(1, 2, 2, style="double"),
        Bond(2, 14, 1, style="single"),
        # Larger 8-membered ring outer arc: 13-12-11-6-4-3-2
        Bond(13, 12, 1, style="single"),
        Bond(12, 11, 1, style="single"),
        Bond(11, 6, 1, style="single"),
        Bond(6, 4, 1, style="single"),
        Bond(4, 3, 1, style="single"),
        Bond(3, 2, 1, style="single"),
        # Gem-dimethyls on pivot 14 pointing into smaller 6-ring
        Bond(14, 15, 1, style="single"),
        Bond(14, 16, 1, style="single"),
    ]
    return MoleculeModel(atoms=atoms, bonds=bonds)


def _inward_cyclohexane_model(
    *,
    methyl_angles_deg: tuple[float, float] = (165.0, 195.0),
    methyl_lengths: tuple[float, float] = (24.0, 28.0),
    methyl_elements: tuple[str, str] = ("C", "C"),
    methyl_explicit: tuple[bool, bool] = (False, False),
    methyl_styles: tuple[str, str] = ("single", "single"),
    methyl_orders: tuple[int, int] = (1, 1),
    pivot_explicit: bool = False,
) -> MoleculeModel:
    radius = 30.0
    atoms = {
        idx: Atom(
            "C",
            radius * math.cos(math.radians(idx * 60.0)),
            radius * math.sin(math.radians(idx * 60.0)),
            explicit_label=(idx == 0 and pivot_explicit),
        )
        for idx in range(6)
    }
    px, py = atoms[0].x, atoms[0].y
    for offset, (ang_deg, length, elem, explicit) in enumerate(
        zip(
            methyl_angles_deg,
            methyl_lengths,
            methyl_elements,
            methyl_explicit,
            strict=True,
        ),
        start=6,
    ):
        rad = math.radians(ang_deg)
        atoms[offset] = Atom(
            elem,
            px + length * math.cos(rad),
            py + length * math.sin(rad),
            explicit_label=explicit,
        )
    bonds = [Bond(i, (i + 1) % 6, 1, style="single") for i in range(6)]
    bonds.append(Bond(0, 6, methyl_orders[0], style=methyl_styles[0]))
    bonds.append(Bond(0, 7, methyl_orders[1], style=methyl_styles[1]))
    return MoleculeModel(atoms=atoms, bonds=bonds)


def test_paclitaxel_core_projects_methyls_outside_smaller_ring_without_spike(
    make_context,
):
    model = _paclitaxel_core_model()
    before = asdict(model)
    p = model.atoms[14]
    expected_l15 = math.hypot(model.atoms[15].x - p.x, model.atoms[15].y - p.y)
    expected_l16 = math.hypot(model.atoms[16].x - p.x, model.atoms[16].y - p.y)

    context = make_context(model)
    render_molecule(context)

    # Pure hydrocarbon: zero atom labels, yet gem-dimethyl display rule runs.
    assert context.state.atom_graphics_state.atom_items == {}
    assert asdict(model) == before

    overrides = context.state.display_atom_positions
    assert set(overrides) == {15, 16}

    # Each methyl keeps its own exact individual bond length.
    x15, y15 = overrides[15]
    x16, y16 = overrides[16]
    assert math.hypot(x15 - p.x, y15 - p.y) == pytest.approx(expected_l15)
    assert math.hypot(x16 - p.x, y16 - p.y) == pytest.approx(expected_l16)

    # Both project into the upper-left exterior sector of the 6-ring, symmetric
    # about its external angle bisector with balanced 45/45/45 spacing.
    th13 = math.atan2(model.atoms[13].y - p.y, model.atoms[13].x - p.x)
    th2 = math.atan2(model.atoms[2].y - p.y, model.atoms[2].x - p.x)
    ext_span = (th13 - th2) % (2.0 * math.pi)
    bisector = th2 + 0.5 * ext_span
    ang15 = math.atan2(y15 - p.y, x15 - p.x)
    ang16 = math.atan2(y16 - p.y, x16 - p.x)

    assert x15 < p.x and x16 < p.x
    assert _angle_diff_rad(ang15, bisector) == pytest.approx(
        _angle_diff_rad(ang16, bisector), abs=1e-6
    )
    assert _angle_diff_rad(ang15, ang16) == pytest.approx(ext_span / 3.0, abs=1e-6)
    assert min(_angle_diff_rad(ang15, th13), _angle_diff_rad(ang16, th13)) == (
        pytest.approx(ext_span / 3.0, abs=1e-6)
    )
    assert min(_angle_diff_rad(ang15, th2), _angle_diff_rad(ang16, th2)) == (
        pytest.approx(ext_span / 3.0, abs=1e-6)
    )

    # Rendered methyl line items and carbon dots match the displayed positions.
    for bond_id, atom_id in ((12, 15), (13, 16)):
        segs = _bond_line_coords(context, bond_id)
        assert len(segs) == 1
        x1, y1, x2, y2 = segs[0]
        assert (x1, y1) == pytest.approx((p.x, p.y))
        assert (x2, y2) == pytest.approx(overrides[atom_id])
        dot = context.state.atom_graphics_state.atom_dots[atom_id]
        assert (dot.pos().x(), dot.pos().y()) == pytest.approx(overrides[atom_id])

    # _neighbor_vectors sees displayed endpoints, and no bond at pivot 14 has
    # a sharp miter spike.
    nb_vecs = context.bonds.line_geometry._neighbor_vectors(14, 13)
    assert len(nb_vecs) == 3
    assert all(vx < 0.0 for vx, _ in nb_vecs)

    half = context.renderer.bond_line_width() / 2.0
    for bond_id in (0, 5, 12, 13):
        assert _max_pivot_corner_distance(context, bond_id, 14) <= 1.25 * half


def test_convex_ring_gem_dimethyl_projects_outside_without_drift(make_context):
    model = _inward_cyclohexane_model(
        methyl_angles_deg=(165.0, 195.0),
        methyl_lengths=(24.0, 28.0),
    )
    before = asdict(model)
    context = make_context(model)
    render_molecule(context)

    assert asdict(model) == before
    overrides = context.state.display_atom_positions
    assert set(overrides) == {6, 7}

    p = model.atoms[0]
    x6, y6 = overrides[6]
    x7, y7 = overrides[7]
    assert x6 > p.x and x7 > p.x
    assert math.hypot(x6 - p.x, y6 - p.y) == pytest.approx(24.0)
    assert math.hypot(x7 - p.x, y7 - p.y) == pytest.approx(28.0)

    ang6 = math.atan2(y6 - p.y, x6 - p.x)
    ang7 = math.atan2(y7 - p.y, x7 - p.x)
    assert _angle_diff_rad(ang6, 0.0) == pytest.approx(math.radians(30.0), abs=1e-6)
    assert _angle_diff_rad(ang7, 0.0) == pytest.approx(math.radians(30.0), abs=1e-6)
    assert _angle_diff_rad(ang6, ang7) == pytest.approx(math.radians(60.0), abs=1e-6)

    half = context.renderer.bond_line_width() / 2.0
    for bond_id in (0, 5, 6, 7):
        assert _max_pivot_corner_distance(context, bond_id, 0) <= 1.25 * half

    # Repeated resolution produces zero drift.
    snapshot = dict(overrides)
    for _ in range(3):
        context.atom_labels.resolve_terminal_label_collisions()
        assert context.state.display_atom_positions == snapshot


def test_ring_methyl_and_terminal_label_rotation_coexist(make_context):
    model = _inward_cyclohexane_model()
    # Add a colliding pair of terminal carbonyls far from the cyclohexane.
    model.atoms[8] = Atom("C", 160.0, -30.0)
    model.atoms[9] = Atom("O", 160.0, 0.0)
    model.atoms[10] = Atom("C", 164.0, -30.0)
    model.atoms[11] = Atom("O", 164.0, 0.0)
    model.bonds.extend(
        [
            Bond(8, 9, 2, style="double_center"),
            Bond(10, 11, 2, style="double_center"),
        ]
    )
    before = asdict(model)
    context = make_context(model)
    render_molecule(context)

    assert asdict(model) == before
    overrides = context.state.display_atom_positions
    assert {6, 7} <= set(overrides)
    assert {9, 11} & set(overrides)

    o1 = context.state.atom_graphics_state.atom_items[9]
    o2 = context.state.atom_graphics_state.atom_items[11]
    assert not o1.mapToScene(o1.glyph_path()).intersects(o2.mapToScene(o2.glyph_path()))


def test_acute_unprojected_junction_has_no_miter_spike(make_context):
    # Stereo bond prevents projection; the acute 25-degree pair at atom 0 must
    # still have clean stroke corners with no backward spike.
    model = _inward_cyclohexane_model(
        methyl_angles_deg=(167.5, 192.5),
        methyl_styles=("single", "wedge"),
    )
    context = make_context(model)
    render_molecule(context)

    assert context.state.display_atom_positions == {}
    half = context.renderer.bond_line_width() / 2.0
    for bond_id in (0, 5, 6):
        assert _max_pivot_corner_distance(context, bond_id, 0) <= 1.25 * half


@pytest.mark.parametrize(
    "options",
    [
        dict(methyl_orders=(1, 2), methyl_styles=("single", "double")),
        dict(methyl_explicit=(False, True)),
        dict(pivot_explicit=True),
        dict(methyl_elements=("C", "O")),
    ],
)
def test_mixed_branches_project_with_labels_and_multiple_bonds(make_context, options):
    model = _inward_cyclohexane_model(**options)
    before = asdict(model)
    ctx = make_context(model)
    render_molecule(ctx)
    positions = ctx.state.display_atom_positions
    assert set(positions) == {6, 7}
    for aid, length, sign in ((6, 24, 1), (7, 28, -1)):
        assert positions[aid] == pytest.approx(
            (30 + length * math.sqrt(3) / 2, sign * length / 2)
        )
    lines = _bond_line_coords(ctx, 7)
    assert len(lines) == model.bonds[7].order
    for x1, y1, x2, y2 in lines:
        assert x2 > x1
        assert (y2 - y1) / (x2 - x1) == pytest.approx(-1 / math.sqrt(3))
    assert asdict(model) == before


def test_only_inward_arm_moves(make_context):
    model = _inward_cyclohexane_model(methyl_angles_deg=(180.0, 0.0))
    ctx = make_context(model)
    render_molecule(ctx)
    assert set(ctx.state.display_atom_positions) == {6}
    x, y = ctx.state.display_atom_positions[6]
    assert (x, abs(y)) == pytest.approx((42, 12 * math.sqrt(3)))
    assert _bond_line_coords(ctx, 7)[0] == pytest.approx((30, 0, 58, 0))


def test_ethyl_and_methyl_use_independent_rotations(make_context):
    model = _inward_cyclohexane_model()
    model.atoms[8] = Atom("C", -10, 12)
    model.bonds.append(Bond(6, 8))
    ctx = make_context(model)
    render_molecule(ctx)
    positions = ctx.state.display_atom_positions
    assert set(positions) == {6, 7, 8}
    # The first arm turns from 165 to 30 degrees, including its second bond.
    assert positions[8] == pytest.approx((30 + 26 * math.sqrt(2), 14 * math.sqrt(2)))
    assert _bond_line_coords(ctx, 8)[0] == pytest.approx((*positions[6], *positions[8]))


def test_three_inward_arms_on_heteroatom_pivot(make_context):
    model = _inward_cyclohexane_model()
    model.atoms[0].element = "P"
    model.atoms[8] = Atom("F", 0, 0)
    model.bonds.append(Bond(0, 8))
    ctx = make_context(model)
    render_molecule(ctx)
    positions = ctx.state.display_atom_positions
    assert set(positions) == {6, 7, 8}
    assert positions[6] == pytest.approx((42, 12 * math.sqrt(3)))
    assert positions[7] == pytest.approx((44, -14 * math.sqrt(3)))
    assert positions[8] == pytest.approx((60, 0))


def _one_branch():
    model = _inward_cyclohexane_model(methyl_angles_deg=(180, 0))
    model.pop_atom(7)
    model.bonds.pop()
    return model


def test_fused_junction_uses_only_common_exterior(make_context):
    model = _one_branch()
    model.atoms[7] = Atom("C", 45, 15 * math.sqrt(3))
    model.bonds.extend([Bond(0, 7), Bond(7, 1)])
    ctx = make_context(model)
    render_molecule(ctx)
    assert set(ctx.state.display_atom_positions) == {6}
    assert ctx.state.display_atom_positions[6] == pytest.approx(
        (30 + 12 * math.sqrt(3), -12)
    )
    assert _bond_line_coords(ctx, 7)[0] == pytest.approx((30, 0, 45, 15 * math.sqrt(3)))


def test_single_branch_and_stale_dot_on_refresh(make_context):
    model = _one_branch()
    ctx = make_context(model)
    render_molecule(ctx)
    assert set(ctx.state.display_atom_positions) == {6}
    assert _bond_line_coords(ctx, 6)[0] == pytest.approx((30, 0, 54, 0))
    model.atoms[6].x, model.atoms[6].y = 50, 10
    ctx.atom_labels.resolve_terminal_label_collisions()
    assert ctx.state.display_atom_positions == {}
    dot = ctx.state.atom_graphics_state.atom_dots[6]
    assert (dot.x(), dot.y()) == pytest.approx((50, 10))
    assert _bond_line_coords(ctx, 6)[0] == pytest.approx((30, 0, 50, 10))


@pytest.mark.parametrize("branched", [False, True])
def test_chain_rotates_rigidly_and_refreshes_inner_joins(make_context, branched):
    model = _one_branch()
    model.atoms[7] = Atom("C", -10, 12)
    model.bonds.append(Bond(6, 7))
    if branched:
        model.atoms[8] = Atom("C", -15, -16)
        model.bonds.append(Bond(6, 8))
    before = asdict(model)
    original = dict(model.atoms)
    ctx = make_context(model)
    render_molecule(ctx)
    expected = {6: (54, 0), 7: (70, -12)}
    if branched:
        expected[8] = (75, 16)
    for _ in range(2):
        assert set(ctx.state.display_atom_positions) == set(expected)
        for aid, xy in expected.items():
            assert ctx.state.display_atom_positions[aid] == pytest.approx(xy)
            dot = ctx.state.atom_graphics_state.atom_dots[aid]
            assert (dot.x(), dot.y()) == pytest.approx(xy)
            start = (30, 0) if aid == 6 else expected[6]
            assert _bond_line_coords(ctx, aid)[0] == pytest.approx((*start, *xy))
        ctx.atom_labels.resolve_terminal_label_collisions()
    assert asdict(model) == before
    assert all(model.atoms[i] is atom for i, atom in original.items())


def test_pendant_ring_and_inner_double_rotate_together(make_context):
    model = _one_branch()
    model.atoms[7] = Atom("C", -18, 15)
    model.atoms[8] = Atom("C", -18, -15)
    model.bonds.extend([Bond(6, 7, 2, style="double"), Bond(7, 8), Bond(8, 6)])
    ctx = make_context(model)
    render_molecule(ctx)
    positions = ctx.state.display_atom_positions
    assert set(positions) == {6, 7, 8}
    assert positions[6] == pytest.approx((54, 0))
    assert positions[7] == pytest.approx((78, -15))
    assert positions[8] == pytest.approx((78, 15))
    assert _bond_line_coords(ctx, 9)[0] == pytest.approx((78, 15, 54, 0))
    lines = _bond_line_coords(ctx, 7)
    assert len(lines) == 2
    # The old ring center is on the wrong side of this displayed edge.
    offsets = sorted(24 * y + 15 * (x - 54) for x, y, _, _ in lines)
    assert offsets[0] == pytest.approx(0)
    assert offsets[1] > 0


def test_alias_uses_same_anchor_as_outward_reference(make_context):
    model = _one_branch()
    model.atoms[6] = Atom("OMe", 0, 0, explicit_label=True)
    reference = _one_branch()
    reference.atoms[6] = Atom("OMe", 60, 0, explicit_label=True)
    ctx, ref = make_context(model), make_context(reference)
    render_molecule(ctx)
    render_molecule(ref)
    assert ctx.state.display_atom_positions[6] == pytest.approx((60, 0))
    item = ctx.state.atom_graphics_state.atom_items[6]
    other = ref.state.atom_graphics_state.atom_items[6]
    assert item.toPlainText() == other.toPlainText()
    assert (item.x(), item.y()) == pytest.approx((other.x(), other.y()))
    assert _bond_line_coords(ctx, 6)[0] == pytest.approx(_bond_line_coords(ref, 6)[0])
    assert model.atoms[6].element == "OMe"


@pytest.mark.parametrize("blocked", ["stereo", "crossing", "native"])
def test_unsafe_distal_branch_skips_whole_move(make_context, blocked):
    model = _one_branch()
    model.atoms[7] = Atom("C", -24, 0)
    model.bonds.append(Bond(6, 7, style="wedge" if blocked == "stereo" else "single"))
    if blocked == "crossing":
        model.atoms.update({8: Atom("C", 70, -20), 9: Atom("C", 70, 20)})
        model.bonds.append(Bond(8, 9))
    ctx = make_context(model)
    if blocked == "native":
        ctx.state.atom_graphics_state.native_labels[7] = SimpleNamespace(text="C")
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}
    assert _bond_line_coords(ctx, 6)[0] == pytest.approx((30, 0, 6, 0))


def test_negative_controls_skip_projection(make_context):
    # 1. External placement (already outside the ring).
    ctx = make_context(_inward_cyclohexane_model(methyl_angles_deg=(-30.0, 30.0)))
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 2. Acyclic gem-dimethyl (pivot not in any ring).
    acyclic = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, 0.0),
            1: Atom("C", -30.0, -20.0),
            2: Atom("C", -30.0, 20.0),
            3: Atom("C", -15.0, -5.0),
            4: Atom("C", -15.0, 5.0),
            5: Atom("C", -60.0, -20.0),
            6: Atom("C", -60.0, 20.0),
        },
        bonds=[
            Bond(0, 1),
            Bond(0, 2),
            Bond(0, 3),
            Bond(0, 4),
            Bond(1, 5),
            Bond(2, 6),
        ],
    )
    ctx = make_context(acyclic)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 3. Stereo or non-plain bond on a methyl.
    for style in ("wedge", "hash", "bold", "wavy", "dotted"):
        ctx = make_context(_inward_cyclohexane_model(methyl_styles=("single", style)))
        render_molecule(ctx)
        assert ctx.state.display_atom_positions == {}

    # 4. Degenerate geometry: zero-length methyl, coincident methyls, flat ring.
    ctx = make_context(_inward_cyclohexane_model(methyl_lengths=(0.0, 24.0)))
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    ctx = make_context(_inward_cyclohexane_model(methyl_angles_deg=(180.0, 180.0)))
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    flat_ring = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, 0.0),
            1: Atom("C", 30.0, 0.0),
            2: Atom("C", 60.0, 0.0),
            3: Atom("C", -30.0, 0.0),
            4: Atom("C", 0.0, -20.0),
            5: Atom("C", 5.0, -20.0),
        },
        bonds=[
            Bond(0, 1),
            Bond(1, 2),
            Bond(2, 3),
            Bond(3, 0),
            Bond(0, 4),
            Bond(0, 5),
        ],
    )
    ctx = make_context(flat_ring)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}


def test_unsafe_new_crossing_or_label_overlap_skips_projection(make_context):
    # 1. Bond across the exterior sector would be crossed by projected methyls.
    crossing_model = _inward_cyclohexane_model()
    crossing_model.atoms[8] = Atom("C", 45.0, -25.0)
    crossing_model.atoms[9] = Atom("C", 45.0, 25.0)
    crossing_model.bonds.append(Bond(8, 9))
    ctx = make_context(crossing_model)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 2. Label placed on one projected methyl ray blocks projection.
    label_blocking = _inward_cyclohexane_model()
    ray_x = 30.0 + 16.0 * math.cos(math.radians(30.0))
    ray_y = 16.0 * math.sin(math.radians(30.0))
    label_blocking.atoms[8] = Atom("O", ray_x, ray_y)
    label_blocking.atoms[9] = Atom("C", ray_x + 30.0, ray_y)
    label_blocking.bonds.append(Bond(8, 9))
    ctx = make_context(label_blocking)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}


def _reflex_ring_model(order: int) -> MoleculeModel:
    """A ring whose methyl points inward at a corner of 240 degrees."""
    points = [
        (0.0, 0.0),
        (17.0, 10.0),
        (40.0, 0.0),
        (40.0, -40.0),
        (-40.0, -40.0),
        (-40.0, 0.0),
        (-17.0, 10.0),
        (0.0, -20.0),
    ]
    model = MoleculeModel(
        atoms={index: Atom("C", x, y) for index, (x, y) in enumerate(points)},
        bonds=[Bond(0, 1, order, "double" if order == 2 else "single")]
        + [Bond(index, (index + 1) % 7, 1) for index in range(1, 7)]
        + [Bond(0, 7, 1)],
    )
    return model


def test_branch_does_not_cross_the_axis_of_a_ring_double_bond(make_context):
    single = make_context(_reflex_ring_model(1))
    render_molecule(single)
    double = make_context(_reflex_ring_model(2))
    render_molecule(double)

    assert 7 in single.state.display_atom_positions
    assert double.state.display_atom_positions == {}


@pytest.mark.parametrize(
    ("far_ends", "moves"), [((), True), ((7,), False), ((7, 8), True)]
)
def test_exocyclic_double_bond_keeps_its_geometry(make_context, far_ends, moves):
    atoms = {
        index: Atom(
            "C",
            60 * math.cos(math.radians(60 * index)),
            60 * math.sin(math.radians(60 * index)),
        )
        for index in range(6)
    }
    atoms[6] = Atom("C", 40.0, 0.0)
    bonds = [Bond(index, (index + 1) % 6, 1) for index in range(6)]
    bonds.append(Bond(0, 6, 2, "double"))
    # Two equal far substituents leave no geometry to protect.
    for atom_id in far_ends:
        atoms[atom_id] = Atom("C", 30.0, 17.0 if atom_id == 7 else -17.0)
        bonds.append(Bond(6, atom_id, 1))
    context = make_context(MoleculeModel(atoms=atoms, bonds=bonds))
    render_molecule(context)

    assert (6 in context.state.display_atom_positions) is moves

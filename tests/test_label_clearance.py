"""Display-only terminal bond rotation clears label collisions without model edits."""

from __future__ import annotations

import math
from dataclasses import asdict

import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QGraphicsLineItem, QGraphicsPolygonItem, QGraphicsScene

from chemvas.adapters.qt.renderer import Renderer
from chemvas.bootstrap.document_cli_shared import (
    offscreen_canvas,
    offscreen_document_scene,
)
from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.features.document_composition import compose_document_state
from chemvas.features.graph import build_bond_adjacency_index
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.canvas.molecule_scene_renderer import render_molecule
from chemvas.ui.molecule.native_atom_labels import NativeAtomLabelItem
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


def _scene_glyph(item: AtomLabelItem):
    return item.mapToScene(item.glyph_path())


def _label_map(scene) -> dict[int, AtomLabelItem]:
    return {
        item.data(1): item for item in scene.items() if isinstance(item, AtomLabelItem)
    }


def _bond_line_coords(context, bond_id: int) -> list[tuple[float, float, float, float]]:
    coords = []
    for item in context.state.bond_graphics_state.bond_items[bond_id]:
        if isinstance(item, QGraphicsLineItem):
            line = item.line()
            coords.append((line.x1(), line.y1(), line.x2(), line.y2()))
    return coords


def _bond_polygon_coords(context, bond_id: int) -> list[list[tuple[float, float]]]:
    polys = []
    for item in context.state.bond_graphics_state.bond_items[bond_id]:
        if isinstance(item, QGraphicsPolygonItem):
            poly = item.polygon()
            polys.append(
                [(poly.at(i).x(), poly.at(i).y()) for i in range(poly.count())]
            )
    return polys


def _parallel_carbonyls_doc(dx: float, bond_length: float = 30.0):
    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": 0.0, "y": -bond_length},
                {"id": 1, "element": "O", "x": 0.0, "y": 0.0},
                {"id": 2, "element": "C", "x": dx, "y": -bond_length},
                {"id": 3, "element": "O", "x": dx, "y": 0.0},
            ],
            "bonds": [
                {"a": 0, "b": 1, "order": 2},
                {"a": 2, "b": 3, "order": 2},
            ],
        }
    )


def _measure_element_glyph(make_context, element: str) -> tuple[float, float]:
    model = MoleculeModel(
        atoms={0: Atom("C", 0.0, -30.0), 1: Atom(element, 0.0, 0.0)},
        bonds=[Bond(0, 1, 1, style="single")],
    )
    context = make_context(model)
    render_molecule(context)
    rect = _scene_glyph(context.state.atom_graphics_state.atom_items[1]).boundingRect()
    return rect.width(), rect.height()


def test_terminal_carbonyl_pair_rotates_and_preserves_model():
    bond_length = 30.0
    with offscreen_canvas(
        _parallel_carbonyls_doc(80.0, bond_length), command="carbonyl-reference"
    ) as (canvas, _):
        labels = _label_map(canvas.scene())
        ref_left, ref_right = labels[1], labels[3]
        width = ref_left.glyph_path().boundingRect().width()
        ref_font = ref_left.font()
        assert ref_right.pos().x() - ref_left.pos().x() == pytest.approx(80.0)

    dx = width * 0.65
    with offscreen_canvas(
        _parallel_carbonyls_doc(dx, bond_length), command="carbonyl-collision"
    ) as (canvas, session):
        labels = _label_map(canvas.scene())
        left, right = labels[1], labels[3]
        assert left.font() == right.font() == ref_font
        assert left.scale() == right.scale() == 1.0
        assert left.rotation() == right.rotation() == 0.0

        ink_left = _scene_glyph(left)
        ink_right = _scene_glyph(right)
        assert not ink_left.intersects(ink_right)
        assert ink_left.boundingRect().right() < ink_right.boundingRect().left()

        # Verify model coordinates remain strictly invariant.
        atoms = session.snapshot_state()["model"]["atoms"]
        ordered = [atoms[k] for k in sorted(atoms, key=int)]
        assert [atom["x"] for atom in ordered] == pytest.approx([0.0, 0.0, dx, dx])
        assert [atom["y"] for atom in ordered] == pytest.approx(
            [-bond_length, 0.0, -bond_length, 0.0]
        )

    # Verify exact rotated endpoint length preservation and bond redraw.
    with offscreen_document_scene(
        _parallel_carbonyls_doc(dx, bond_length), command="carbonyl-geometry"
    ) as context:
        overrides = context.state.display_atom_positions
        assert set(overrides) == {1, 3}
        for atom_id, pivot_id, bond_id in ((1, 0, 0), (3, 2, 1)):
            pivot = context.model.atoms[pivot_id]
            canon = context.model.atoms[atom_id]
            rx, ry = overrides[atom_id]
            assert math.hypot(rx - pivot.x, ry - pivot.y) == pytest.approx(bond_length)
            angle = math.acos(
                max(
                    -1.0,
                    min(
                        1.0,
                        (
                            (rx - pivot.x) * (canon.x - pivot.x)
                            + (ry - pivot.y) * (canon.y - pivot.y)
                        )
                        / (bond_length * bond_length),
                    ),
                )
            )
            assert 0.0 < math.degrees(angle) < 25.0
            # Redrawn double-bond strokes tilt along the rotated bond direction.
            segs = _bond_line_coords(context, bond_id)
            assert len(segs) == 2
            seg_dx = segs[0][2] - segs[0][0]
            seg_dy = segs[0][3] - segs[0][1]
            rot_dx = rx - pivot.x
            rot_dy = ry - pivot.y
            cross = abs(seg_dx * rot_dy - seg_dy * rot_dx)
            assert cross / (math.hypot(seg_dx, seg_dy) * bond_length) < 1e-4


@pytest.mark.parametrize("stereo_style", ["wedge", "hash"])
def test_carbonyl_rotates_while_stereo_bond_stays_fixed(make_context, stereo_style):
    bond_length = 30.0
    width, _ = _measure_element_glyph(make_context, "O")

    # Reference carbonyl alone to find its canonical glyph center (handles any
    # double-bond normal offset cleanly across platforms).
    carbonyl_ref_model = MoleculeModel(
        atoms={
            0: Atom("C", -26.0, -45.0),
            1: Atom("C", 0.0, -30.0),
            2: Atom("C", 26.0, -45.0),
            3: Atom("O", 0.0, 0.0),
        },
        bonds=[
            Bond(0, 1, 1, style="single"),
            Bond(1, 2, 1, style="single"),
            Bond(1, 3, 2, style="double"),
        ],
    )
    carbonyl_ref = make_context(carbonyl_ref_model)
    render_molecule(carbonyl_ref)
    carb_center = (
        _scene_glyph(carbonyl_ref.state.atom_graphics_state.atom_items[3])
        .boundingRect()
        .center()
    )
    ref_font = carbonyl_ref.state.atom_graphics_state.atom_items[3].font()

    # Place a terminal stereo O overlapping the carbonyl O (analogous to 43/40).
    stereo_x = carb_center.x() + width * 0.60
    stereo_y = carb_center.y() + 1.5
    stereo_pivot_x = stereo_x + bond_length * math.cos(math.radians(30.0))
    stereo_pivot_y = stereo_y + bond_length * math.sin(math.radians(30.0))

    stereo_ref_model = MoleculeModel(
        atoms={
            4: Atom("C", stereo_pivot_x, stereo_pivot_y),
            5: Atom("O", stereo_x, stereo_y),
        },
        bonds=[Bond(4, 5, 1, style=stereo_style)],
    )
    stereo_ref = make_context(stereo_ref_model)
    render_molecule(stereo_ref)
    ref_stereo_pos = stereo_ref.state.atom_graphics_state.atom_items[5].pos()
    ref_stereo_lines = _bond_line_coords(stereo_ref, 0)
    ref_stereo_polys = _bond_polygon_coords(stereo_ref, 0)

    combined = MoleculeModel(
        atoms={
            0: Atom("C", -26.0, -45.0),
            1: Atom("C", 0.0, -30.0),
            2: Atom("C", 26.0, -45.0),
            3: Atom("O", 0.0, 0.0),
            4: Atom("C", stereo_pivot_x, stereo_pivot_y),
            5: Atom("O", stereo_x, stereo_y),
        },
        bonds=[
            Bond(0, 1, 1, style="single"),
            Bond(1, 2, 1, style="single"),
            Bond(1, 3, 2, style="double"),
            Bond(4, 5, 1, style=stereo_style),
        ],
    )
    before = asdict(combined)
    context = make_context(combined)
    render_molecule(context)

    assert asdict(combined) == before
    overrides = context.state.display_atom_positions
    assert 3 in overrides
    assert 5 not in overrides

    carb_item = context.state.atom_graphics_state.atom_items[3]
    stereo_item = context.state.atom_graphics_state.atom_items[5]
    assert not _scene_glyph(carb_item).intersects(_scene_glyph(stereo_item))
    assert carb_item.font() == stereo_item.font() == ref_font
    assert carb_item.scale() == stereo_item.scale() == 1.0
    assert carb_item.rotation() == stereo_item.rotation() == 0.0

    # Stereo label and stereo bond graphics are strictly untouched.
    assert stereo_item.pos() == ref_stereo_pos
    assert _bond_line_coords(context, 3) == ref_stereo_lines
    assert _bond_polygon_coords(context, 3) == ref_stereo_polys

    # Carbonyl bond length preserved around fixed pivot atom 1.
    rx, ry = overrides[3]
    assert math.hypot(rx - 0.0, ry - (-30.0)) == pytest.approx(bond_length)


@pytest.mark.parametrize(
    ("elem_a", "elem_b", "order", "style"),
    [
        ("S", "S", 2, "double_center"),
        ("Cl", "N", 1, "single"),
        ("F", "Br", 1, "single"),
    ],
)
def test_generic_plain_element_rotation_not_oxygen_specific(
    make_context, elem_a, elem_b, order, style
):
    bond_length = 30.0
    w_a, _ = _measure_element_glyph(make_context, elem_a)
    w_b, _ = _measure_element_glyph(make_context, elem_b)
    dx = min(w_a, w_b) * 0.55

    model = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, -bond_length),
            1: Atom(elem_a, 0.0, 0.0),
            2: Atom("C", dx, -bond_length),
            3: Atom(elem_b, dx, 0.0),
        },
        bonds=[
            Bond(0, 1, order, style=style),
            Bond(2, 3, order, style=style),
        ],
    )
    before = asdict(model)
    context = make_context(model)
    render_molecule(context)

    assert asdict(model) == before
    overrides = context.state.display_atom_positions
    assert overrides
    for atom_id, pivot_id in ((1, 0), (3, 2)):
        if atom_id in overrides:
            rx, ry = overrides[atom_id]
            pivot = model.atoms[pivot_id]
            assert math.hypot(rx - pivot.x, ry - pivot.y) == pytest.approx(bond_length)

    item_a = context.state.atom_graphics_state.atom_items[1]
    item_b = context.state.atom_graphics_state.atom_items[3]
    assert not _scene_glyph(item_a).intersects(_scene_glyph(item_b))
    assert item_a.scale() == item_b.scale() == 1.0
    assert item_a.rotation() == item_b.rotation() == 0.0


def test_ring_bonds_and_atoms_remain_invariant_when_exocyclic_bond_rotates(
    make_context,
):
    bond_length = 30.0
    width, _ = _measure_element_glyph(make_context, "O")

    ring_atoms = {}
    for idx in range(6):
        ang = math.radians(idx * 60.0)
        ring_atoms[idx] = Atom(
            "C",
            bond_length * math.cos(ang),
            bond_length * math.sin(ang),
        )
    ring_bonds = [Bond(i, (i + 1) % 6, 1, style="single") for i in range(6)]
    # Exocyclic carbonyl pointing +x from ring vertex 0 at (30, 0) to (60, 0).
    ring_atoms[6] = Atom("O", 2.0 * bond_length, 0.0)
    exocyclic_bond = Bond(0, 6, 2, style="double_center")

    ref_model = MoleculeModel(
        atoms={k: Atom(v.element, v.x, v.y) for k, v in ring_atoms.items()},
        bonds=[*ring_bonds, exocyclic_bond],
    )
    ref_context = make_context(ref_model)
    render_molecule(ref_context)
    ref_ring_lines = [_bond_line_coords(ref_context, i) for i in range(6)]

    # Add a fixed wedge O colliding with exocyclic O(6).
    atoms_with_wedge = {k: Atom(v.element, v.x, v.y) for k, v in ring_atoms.items()}
    atoms_with_wedge[7] = Atom("C", 2.0 * bond_length + 26.0, 20.0)
    atoms_with_wedge[8] = Atom("O", 2.0 * bond_length + width * 0.55, 2.0)
    full_model = MoleculeModel(
        atoms=atoms_with_wedge,
        bonds=[*ring_bonds, exocyclic_bond, Bond(7, 8, 1, style="wedge")],
    )
    before = asdict(full_model)
    context = make_context(full_model)
    render_molecule(context)

    assert asdict(full_model) == before
    assert set(context.state.display_atom_positions) == {6}
    for ring_bond_id in range(6):
        assert _bond_line_coords(context, ring_bond_id) == ref_ring_lines[ring_bond_id]

    rx, ry = context.state.display_atom_positions[6]
    assert math.hypot(rx - ring_atoms[0].x, ry - ring_atoms[0].y) == pytest.approx(
        bond_length
    )
    assert not _scene_glyph(context.state.atom_graphics_state.atom_items[6]).intersects(
        _scene_glyph(context.state.atom_graphics_state.atom_items[8])
    )


def test_relayout_has_no_accumulated_drift_and_clears_stale_adjustments():
    bond_length = 30.0
    with offscreen_document_scene(
        _parallel_carbonyls_doc(80.0, bond_length), command="relayout-clearance"
    ) as context:
        labels = _label_map(context.scene)
        left, right = labels[1], labels[3]
        origin_left = left.pos()
        origin_bond0 = _bond_line_coords(context, 0)
        assert context.state.display_atom_positions == {}

        width = left.glyph_path().boundingRect().width()
        dx = width * 0.65
        context.model.atoms[2].x = dx
        context.model.atoms[3].x = dx
        context.atom_labels.relayout_atom_labels([1, 2, 3])

        rotated_positions = (left.pos(), right.pos())
        rotated_overrides = dict(context.state.display_atom_positions)
        rotated_bond0 = _bond_line_coords(context, 0)
        assert rotated_overrides
        assert not _scene_glyph(left).intersects(_scene_glyph(right))
        assert rotated_bond0 != origin_bond0

        # Repeated relayouts in any order must never drift.
        for atom_id in (3, 1, 1, 3, 0, 2):
            context.atom_labels.relayout_atom_label(atom_id)
            assert (left.pos(), right.pos()) == rotated_positions
            assert context.state.display_atom_positions == rotated_overrides

        # Moving the peer back apart clears stale adjustments on label and bond.
        context.model.atoms[2].x = 80.0
        context.model.atoms[3].x = 80.0
        context.atom_labels.relayout_atom_label(1)
        assert context.state.display_atom_positions == {}
        assert left.pos() == origin_left
        assert _bond_line_coords(context, 0) == origin_bond0


def test_rotation_avoids_new_collision_with_nearby_obstacle(make_context):
    bond_length = 30.0
    width, height = _measure_element_glyph(make_context, "O")

    # Carbonyl C(0)=(0,-30) = O(1)=(0,0) collides with a fixed wedge O(3) directly
    # below-center at (0, height*0.72). Rotating O(1) to the right (+x) would hit
    # a fixed wedge O(5) placed at (width*1.35, -0.5), so O(1) must rotate left (-x).
    model = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, -bond_length),
            1: Atom("O", 0.0, 0.0),
            2: Atom("C", 0.0, height * 0.72 + bond_length),
            3: Atom("O", 0.0, height * 0.72),
            4: Atom("C", width * 1.35 + bond_length, -0.5),
            5: Atom("O", width * 1.35, -0.5),
        },
        bonds=[
            Bond(0, 1, 2, style="double_center"),
            Bond(2, 3, 1, style="wedge"),
            Bond(4, 5, 1, style="wedge"),
        ],
    )
    context = make_context(model)
    render_molecule(context)

    overrides = context.state.display_atom_positions
    assert set(overrides) == {1}
    rx, ry = overrides[1]
    assert rx < 0.0
    assert math.hypot(rx - 0.0, ry - (-bond_length)) == pytest.approx(bond_length)

    ink_1 = _scene_glyph(context.state.atom_graphics_state.atom_items[1])
    ink_3 = _scene_glyph(context.state.atom_graphics_state.atom_items[3])
    ink_5 = _scene_glyph(context.state.atom_graphics_state.atom_items[5])
    assert not ink_1.intersects(ink_3)
    assert not ink_1.intersects(ink_5)


def test_negative_controls_do_not_rotate(make_context):
    bond_length = 30.0
    width, _ = _measure_element_glyph(make_context, "O")
    close = width * 0.65

    # 1. Close but non-colliding terminal carbonyls.
    non_colliding = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, -bond_length),
            1: Atom("O", 0.0, 0.0),
            2: Atom("C", width * 1.6, -bond_length),
            3: Atom("O", width * 1.6, 0.0),
        },
        bonds=[
            Bond(0, 1, 2, style="double_center"),
            Bond(2, 3, 2, style="double_center"),
        ],
    )
    ctx = make_context(non_colliding)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 2. Bonded pair overlapping closely.
    bonded = MoleculeModel(
        atoms={0: Atom("O", 0.0, 0.0), 1: Atom("O", close, 0.0)},
        bonds=[Bond(0, 1, 1, style="single")],
    )
    ctx = make_context(bonded)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 3. Unbonded atoms (not terminal bonds).
    unbonded = MoleculeModel(
        atoms={0: Atom("O", 0.0, 0.0), 1: Atom("O", close, 0.0)},
        bonds=[],
    )
    ctx = make_context(unbonded)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 4. Non-terminal (degree-2) colliding atoms.
    internal = MoleculeModel(
        atoms={
            0: Atom("C", -25.0, -15.0),
            1: Atom("O", 0.0, 0.0),
            2: Atom("C", -25.0, 15.0),
            3: Atom("C", close + 25.0, -15.0),
            4: Atom("O", close, 0.0),
            5: Atom("C", close + 25.0, 15.0),
        },
        bonds=[
            Bond(0, 1, 1, style="single"),
            Bond(1, 2, 1, style="single"),
            Bond(3, 4, 1, style="single"),
            Bond(4, 5, 1, style="single"),
        ],
    )
    ctx = make_context(internal)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 5. Both colliding terminal bonds are stereo (wedge vs hash).
    both_stereo = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, -bond_length),
            1: Atom("O", 0.0, 0.0),
            2: Atom("C", close, -bond_length),
            3: Atom("O", close, 0.0),
        },
        bonds=[
            Bond(0, 1, 1, style="wedge"),
            Bond(2, 3, 1, style="hash"),
        ],
    )
    ctx = make_context(both_stereo)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions == {}

    # 6. Non-plain labels (hydrides and isotopes) are not rotated.
    for label in ("NH2", "18O"):
        non_plain = MoleculeModel(
            atoms={
                0: Atom("C", 0.0, -bond_length),
                1: Atom(label, 0.0, 0.0),
                2: Atom("C", close, -bond_length),
                3: Atom(label, close, 0.0),
            },
            bonds=[
                Bond(0, 1, 1, style="single"),
                Bond(2, 3, 1, style="single"),
            ],
        )
        ctx = make_context(non_plain)
        render_molecule(ctx)
        assert ctx.state.display_atom_positions == {}

    # 7. Native labels are excluded from rotation and collision processing.
    native_model = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, -bond_length),
            1: Atom("O", 0.0, 0.0),
            2: Atom("C", close, -bond_length),
            3: Atom("O", close, 0.0),
        },
        bonds=[
            Bond(0, 1, 2, style="double_center"),
            Bond(2, 3, 2, style="double_center"),
        ],
    )
    ctx = make_context(native_model)
    render_molecule(ctx)
    assert ctx.state.display_atom_positions
    for atom_id in (1, 3):
        old_item = ctx.state.atom_graphics_state.atom_items[atom_id]
        ctx.scene.removeItem(old_item)
        native_item = NativeAtomLabelItem(hit_padding=0.0, hit_radius=None)
        native_item.setData(0, "atom")
        native_item.setData(1, atom_id)
        ctx.scene.addItem(native_item)
        ctx.state.atom_graphics_state.atom_items[atom_id] = native_item
    ctx.atom_labels.resolve_terminal_label_collisions()
    assert ctx.state.display_atom_positions == {}


def test_native_bond_redraw_keeps_document_clearance(make_context, monkeypatch):
    """A per-bond stroke width must never move labels elsewhere in the scene."""
    from chemvas.ui.molecule import atom_label_renderer

    model = MoleculeModel(
        atoms={0: Atom("C", 0, 0), 1: Atom("Cl", 30, 0), 2: Atom("N", 33, 3)},
        bonds=[Bond(0, 1, 1, style="single")],
    )
    context = make_context(model)
    render_molecule(context)
    original = dict(context.state.display_atom_positions)
    document_width = context.renderer.bond_line_width()
    context.state.bond_graphics_state.native_metrics[0, 1] = {
        "bond_line_width": document_width / 3,
        "bond_spacing_px": 3.0,
    }
    solve = atom_label_renderer.compute_terminal_label_display_positions
    widths = []

    def observe(scene):
        widths.append(scene.renderer.bond_line_width())
        return solve(scene)

    monkeypatch.setattr(
        atom_label_renderer, "compute_terminal_label_display_positions", observe
    )
    context.bonds.redraw_bond(0)
    context.bonds.update_bond_geometry(0)
    assert widths and set(widths) == {document_width}
    assert context.state.display_atom_positions == original

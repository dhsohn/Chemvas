"""Mixed saves verify native and cross-boundary stacking, not working-only pairs."""

from __future__ import annotations

import pytest

from chemvas.domain.document import Atom, Bond
from chemvas.features.cdxml_document import parse_cdxml_document
from tests.canvas_factory import build_canvas_view
from tests.test_cdxml_export import _simple_state
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_structure_clipboard import _open, _paste

# One native chain whose first and last bonds cross, ending in O(H).
CROSSED = (
    b'<CDXML><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
    b'<n id="3" p="100 100"/><n id="4" p="140 140"/><n id="5" p="140 100"/>'
    b'<n id="6" p="100 140" Element="8" NumHydrogens="1"><t><s>OH</s></t></n>'
    b'<b id="7" B="3" E="4"/><b id="8" B="4" E="5"/><b id="9" B="5" E="6"/>'
    b"</fragment></page></CDXML>"
)


@pytest.fixture
def views(qt_application):
    pair = build_canvas_view(), build_canvas_view()
    yield pair
    for view in pair:
        view.close()
        view.deleteLater()
    qt_application.processEvents()


def _mixed_chain(views, raw):
    source, target = views
    _open(source, raw)
    session = target.services.canvas_document_session_service
    session.apply_state(
        _simple_state(
            atoms={
                0: Atom("C", -140, 0),
                1: Atom("C", -100, -30),
                2: Atom("C", -60, 0),
            },
            bonds=[Bond(0, 1), Bond(1, 2)],
        )
    )
    assert _paste(target, _copy(source))
    return target, session


def _ranks(view, *bond_ids):
    """Stacking position of each bond's line, bottom to top."""
    order = view.scene().items()[::-1]
    items = view.runtime_state.bond_graphics_state.bond_items
    return [order.index(items[bond_id][0]) for bond_id in bond_ids]


def _assert_refused(session, tmp_path, match="cannot restore this overlapping paint"):
    path = tmp_path / "existing.cdxml"
    path.write_bytes(b"keep existing destination")
    with pytest.raises(ValueError, match=match):
        session.save_to_file(str(path))
    assert path.read_bytes() == b"keep existing destination"


@pytest.mark.parametrize("bond_id", [0, 1])
def test_restyled_working_bond_does_not_block_mixed_save(views, tmp_path, bond_id):
    target, session = _mixed_chain(views, _carbon_bond("O", "8", "1"))
    target.services.scene_transform_controller.apply_bond_style(bond_id, "double", 2)
    path = tmp_path / "mixed.cdxml"
    session.save_to_file(str(path))
    reopened = parse_cdxml_document(path.read_bytes())
    assert reopened.has_snapshot
    assert reopened.state["model"]["bonds"][bond_id]["order"] == 2
    session.apply_state(reopened.state)
    session.save_to_file(str(path))


@pytest.mark.parametrize("working_below", [False, True])
def test_unreplayable_native_working_crossing_still_refuses(
    views, tmp_path, working_below
):
    target, session = _mixed_chain(views, _carbon_bond("O", "8", "1"))
    state = session.snapshot_state()
    model = state["model"]
    native = model["bonds"][-1]
    ends = [model["atoms"][native[key]] for key in ("a", "b")]
    x, y = (sum(atom[axis] for atom in ends) / 2 for axis in ("x", "y"))
    first = model["next_atom_id"]
    for offset, dy in enumerate((-15, 15)):
        model["atoms"][first + offset] = dict(
            element="C", x=x, y=y + dy, color="#000000", explicit_label=False
        )
    model["next_atom_id"] = first + 2
    crossing = dict(a=first, b=first + 1, order=1, style="single", color="#000000")
    index = 0 if working_below else len(model["bonds"])
    model["bonds"].insert(index, crossing)
    session.apply_state(state)
    native_id = len(model["bonds"]) - (1 if working_below else 2)
    lower, upper = (index, native_id) if working_below else (native_id, index)
    ranks = _ranks(target, lower, upper)
    lower, upper = (lower, upper) if ranks[0] < ranks[1] else (upper, lower)
    # Rebuilding the lower bond raises it, which the snapshot cannot replay.
    target.render_context.bonds.redraw_bond(lower)
    low_rank, high_rank = _ranks(target, lower, upper)
    assert low_rank > high_rank
    _assert_refused(session, tmp_path)


def test_native_only_crossing_is_still_checked_in_mixed_drawing(views, tmp_path):
    target, session = _mixed_chain(views, CROSSED)
    # Working chain bonds are 0 and 1; the crossing native bonds are 2 and 4.
    lower, upper = sorted((2, 4), key=lambda bond_id: _ranks(target, bond_id))
    target.render_context.bonds.redraw_bond(lower)
    path = tmp_path / "native-crossing.cdxml"
    session.save_to_file(str(path))
    session.apply_state(parse_cdxml_document(path.read_bytes()).state)
    low_rank, high_rank = _ranks(target, upper, lower)
    assert low_rank < high_rank
    # Reversing the now retained native order cannot be replayed.
    target.render_context.bonds.redraw_bond(upper)
    _assert_refused(session, tmp_path, "conflicts with overlapping scene artwork")

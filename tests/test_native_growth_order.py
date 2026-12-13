"""Growth on a directly opened native document saves and reopens in order."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QImage, QPainter

from chemvas.features.document_files import read_document
from chemvas.ui.canvas.native_document_layout import native_object_projections
from chemvas.ui.export.cdxml_paint_pairs import painted_pairs
from chemvas.ui.export.export_scope import item_export_bounds
from chemvas.ui.scene.scene_decoration_access import add_mark_for
from tests.test_mixed_working_paste import views as views
from tests.test_native_direct_edits import (
    TOOLS,
    _atom_at_right,
    _document,
    _nitrogen,
    _Probe,
)
from tests.test_native_structure_growth import _grow


@pytest.mark.parametrize("tool", TOOLS)
def test_grown_native_document_saves(views, tmp_path, tool):
    view = _document(views, _nitrogen(""), False)
    session = view.services.canvas_document_session_service
    _grow(view, _atom_at_right(view), tool)
    assert not session.save_to_file(str(tmp_path / f"{tool}.cdxml"))


def _saved(view, path):
    session = view.services.canvas_document_session_service
    assert not session.save_to_file(str(path))
    return read_document(path).state


def _bond_keys(model):
    return sorted((min(b["a"], b["b"]), max(b["a"], b["b"])) for b in model["bonds"])


def _render(view):
    view.scene().clearSelection()
    image = QImage(240, 240, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    try:
        view.scene().render(
            painter, QRectF(0, 0, 240, 240), QRectF(-160, -120, 120, 120)
        )
    finally:
        painter.end()
    return image


@pytest.mark.parametrize("tool", TOOLS)
def test_grown_native_document_reopens_with_the_same_picture(views, tmp_path, tool):
    view = _document(views, _nitrogen(""), False)
    _grow(view, _atom_at_right(view), tool)
    assert len(view.model.atoms) > 2
    live = view.services.canvas_document_session_service.snapshot_state()
    before = _render(view)
    path = tmp_path / f"{tool}.cdxml"

    reopened = _saved(view, path)

    assert _bond_keys(reopened["model"]) == _bond_keys(live["model"])
    assert len(reopened["model"]["atoms"]) == len(live["model"]["atoms"])
    other = views[0]
    other.services.canvas_document_session_service.apply_state(reopened)
    assert _render(other) == before
    # Saving the reopened document again is stable.
    assert not other.services.canvas_document_session_service.save_to_file(
        str(tmp_path / "again.cdxml")
    )


def _grown(views, tool="acetyl"):
    view = _document(views, _nitrogen(""), False)
    _grow(view, _atom_at_right(view), tool)
    return view


def _recolor_new_bond(view, color):
    index = len(view.model.bonds) - 1
    view.model.bonds[index].color = color
    view.render_context.bonds.redraw_bond(index)


def _refused(view, path):
    session = view.services.canvas_document_session_service
    path.write_bytes(b"keep existing destination")
    with pytest.raises(ValueError, match="paint order"):
        session.save_to_file(str(path))
    assert path.read_bytes() == b"keep existing destination"


def test_joined_bonds_of_different_colors_still_protect_order(views, tmp_path):
    view = _grown(views)
    _recolor_new_bond(view, "#ff0000")

    _refused(view, tmp_path / "colors.cdxml")


def test_new_bond_crossing_an_existing_bond_still_protects_order(views, tmp_path):
    view = _document(views, _nitrogen(""), False)
    builder = view.services.structure_build_service
    middle = builder.atom_point(_atom_at_right(view)) - QPointF(10, 0)
    probe = _Probe(view)
    assert (
        builder.add_bond_between_points(
            middle - QPointF(0, 20), middle + QPointF(0, 20), "single", 1
        )
        is None
    )
    probe.refused("paint order")


def _add_unchecked_crossing(view):
    builder = view.services.structure_build_service
    middle = builder.atom_point(_atom_at_right(view)) - QPointF(10, 0)
    with patch("chemvas.ui.molecule.native_edit_guard.require_savable_native_edit"):
        assert (
            builder.add_bond_between_points(
                middle - QPointF(0, 20), middle + QPointF(0, 20), "single", 1
            )
            is not None
        )


def test_crossing_still_protected_by_save(views, tmp_path):
    view = _document(views, _nitrogen(""), False)
    _add_unchecked_crossing(view)
    _refused(view, tmp_path / "crossing.cdxml")


def _middle_of_new_bond(view):
    bond = view.model.bonds[-1]
    builder = view.services.structure_build_service
    return (builder.atom_point(bond.a) + builder.atom_point(bond.b)) / 2


def _bond_pairs(view):
    return {
        pair for pair in _pairs(view) if pair[0][0] == "bonds" and pair[1][0] == "bonds"
    }


def _pairs(view):
    context = view.render_context
    projections = native_object_projections(context)
    bounds = {i: item_export_bounds(i) for items in projections.values() for i in items}
    return painted_pairs(projections, context, bounds, None)


def test_mark_over_a_new_bond_still_protects_order(views, tmp_path):
    view = _grown(views)
    probe = _Probe(view)
    assert add_mark_for(view, _middle_of_new_bond(view), kind="plus") is None
    probe.refused("paint order")
    with patch("chemvas.ui.molecule.native_edit_guard.require_savable_native_edit"):
        mark = add_mark_for(view, _middle_of_new_bond(view), kind="plus")
    mark.setSelected(False)

    _refused(view, tmp_path / "mark.cdxml")
    assert any(key[0] == "marks" for pair in _pairs(view) for key in pair)


def test_only_identically_inked_joins_are_ignored(views):
    view = _grown(views)
    assert not _bond_pairs(view)

    _recolor_new_bond(view, "#ff0000")

    assert _bond_pairs(view)


def test_crossing_bonds_without_a_shared_atom_are_not_ignored(views):
    view = _document(views, _nitrogen(""), False)
    _add_unchecked_crossing(view)
    assert _bond_pairs(view)

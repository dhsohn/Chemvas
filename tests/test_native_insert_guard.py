"""Inserts a native document cannot save are refused and never poison later edits."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPointF, QRectF

from tests.test_mixed_working_paste import views as views
from tests.test_native_direct_edits import (
    _atom_at_right,
    _document,
    _nitrogen,
    _Probe,
    _relabel,
)


def _bracket(view):
    return view.services.scene_decoration_service.add_ts_bracket(
        QRectF(10, 10, 40, 40), bracket_kind="square"
    )


def _ellipse(view):
    return view.services.scene_decoration_service.add_shape(
        QRectF(10, 10, 40, 40), shape_kind="ellipse"
    )


def _orbital(view):
    return view.services.scene_decoration_service.add_orbital(QPointF(30, 30))


@pytest.mark.parametrize("add", [_bracket, _ellipse, _orbital])
def test_unsupported_new_annotation_is_refused_and_later_edits_work(views, add):
    view = _document(views, _nitrogen(""), False)
    probe = _Probe(view)
    assert add(view) is None
    probe.refused("")
    # The refusal left no record behind to fail a later unrelated edit.
    probe.errors.clear()
    _relabel(view, _atom_at_right(view), "O")
    probe.committed()


def test_standalone_unsupported_label_is_refused(views):
    view = _document(views, _nitrogen(""), False)
    probe = _Probe(view)
    assert view.services.atom_label_service.add_labelled_atom("Ph", 300, 200) is None
    probe.refused("elemental label")


def test_standalone_supported_label_is_recorded(views):
    view = _document(views, _nitrogen(""), False)
    probe = _Probe(view)
    assert view.services.atom_label_service.add_labelled_atom("O", 300, 200) is not None
    probe.committed()


def test_refused_insert_keeps_redo_stack(views):
    view = _document(views, _nitrogen(""), False)
    _relabel(view, _atom_at_right(view), "O")
    view.services.history_service.undo()
    probe = _Probe(view)
    assert probe.redo
    assert _ellipse(view) is None
    probe.refused("")

"""Paste refuses the bond style/order pairs that editing and native save refuse."""

from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import Mock, patch

import pytest
from PyQt6.QtCore import QMimeData
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from chemvas.domain.document import (
    CLIPBOARD_SELECTION_VERSION,
    VALID_BOND_ORDERS,
    VALID_BOND_STYLES,
    validate_clipboard_selection_payload,
)
from chemvas.domain.document.bond_compatibility import incompatible_bond_style_reason
from chemvas.features import rendering
from tests.canvas_factory import build_canvas_view

_ALLOWED_ORDERS = {
    **dict.fromkeys(("single", "bold_in", "bold_center", "bold_out"), {1, 2, 3}),
    **dict.fromkeys(("wavy", "hash_plain", "wedge", "hash", "dotted"), {1}),
    **dict.fromkeys(("double", "double_left", "double_center", "double_outer"), {2}),
    **dict.fromkeys(
        (
            "double_either",
            "dotted_double",
            "dotted_double_center",
            "dotted_double_outer",
        ),
        {2},
    ),
    "triple": {3},
}
_PAIRS = [
    (order, style)
    for style in sorted(VALID_BOND_STYLES)
    for order in sorted(VALID_BOND_ORDERS)
]


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def canvas(app):
    del app
    view = build_canvas_view()
    yield view
    view.close()
    view.deleteLater()


def _payload(order: int, style: str) -> dict:
    atom = {"element": "C", "y": 0.0, "color": "#000000", "explicit_label": False}
    return {
        "format": "chemvas-selection",
        "version": CLIPBOARD_SELECTION_VERSION,
        "atoms": [{"id": 0, "x": 0.0, **atom}, {"id": 1, "x": 20.0, **atom}],
        "bonds": [{"a": 0, "b": 1, "order": order, "style": style, "color": "#000000"}],
        "rings": [],
        "marks": [],
        "scene_items": [],
    }


def _paste_with_shortcut(canvas, payload: dict) -> Mock:
    mime = QMimeData()
    mime.setData(
        str(canvas.CLIPBOARD_SELECTION_MIME), json.dumps(payload).encode("utf-8")
    )
    board = Mock(mimeData=Mock(return_value=mime))
    controller = canvas.services.scene_clipboard_controller
    with (
        patch.object(controller, "_clipboard", return_value=board),
        patch.object(QMessageBox, "warning") as warning,
    ):
        # StandardKey.Paste is Cmd+V on macOS and Ctrl+V elsewhere.
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Paste))
    board.mimeData.assert_called()
    return warning


def test_feature_export_is_the_domain_policy():
    assert rendering.incompatible_bond_style_reason is incompatible_bond_style_reason
    assert set(_ALLOWED_ORDERS) == VALID_BOND_STYLES


@pytest.mark.parametrize(("order", "style"), _PAIRS)
def test_validation_matches_the_bond_policy(order, style):
    allowed = order in _ALLOWED_ORDERS[style]
    assert (incompatible_bond_style_reason(style, order) is None) is allowed
    assert validate_clipboard_selection_payload(_payload(order, style)) is allowed


@pytest.mark.parametrize(
    ("order", "style"), [(2, "hash_plain"), (2, "wavy"), (3, "dotted"), (1, "triple")]
)
def test_shortcut_paste_refuses_incompatible_bond(canvas, order, style):
    warning = _paste_with_shortcut(canvas, _payload(order, style))
    warning.assert_called_once()
    assert not canvas.model.atoms
    assert not canvas.model.bonds


@pytest.mark.parametrize(
    ("order", "style"), [(1, "hash_plain"), (1, "wavy"), (2, "bold_in"), (3, "single")]
)
def test_shortcut_paste_keeps_supported_bond(canvas, order, style):
    warning = _paste_with_shortcut(canvas, _payload(order, style))
    warning.assert_not_called()
    assert [(bond.order, bond.style) for bond in canvas.model.bonds] == [(order, style)]


def test_cut_cannot_discard_a_legacy_bond_that_paste_refuses(canvas):
    from chemvas.features.cdxml_document import parse_cdxml_document
    from tests.test_native_bond_policy import _native_bond

    state = parse_cdxml_document(_native_bond('Order="2"')).state
    state["model"]["bonds"][0]["style"] = "hash_plain"
    session = canvas.services.canvas_document_session_service
    session.apply_state(state)
    canvas.services.selection.select_all()
    before = session.snapshot_state()
    board = Mock()
    controller = canvas.services.scene_clipboard_controller
    with (
        patch.object(controller, "_clipboard", return_value=board),
        patch.object(QMessageBox, "warning") as warning,
    ):
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Cut))
    warning.assert_called_once()
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before

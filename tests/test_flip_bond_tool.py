"""Direction changes must target a bond, even when atom and bond IDs coincide."""

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest

from tests.native_canvas_support import app as app
from tests.native_canvas_support import canvas as canvas


@pytest.mark.parametrize("style", ["wedge", "hash"])
def test_flip_ignores_atom_with_same_id_as_distant_bond(canvas, app, style):
    for x in (0, 120):
        canvas.services.structure_build_service.add_bond_between_points(
            QPointF(x, 0), QPointF(x + 40, 0), style=style, order=1
        )
    canvas.services.tool_mode_controller.set_tool("flip")
    app.processEvents()
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    history = canvas.services.history_service
    before = snapshot()
    stacks = history.capture_stack_snapshot()

    def click(x, kind):
        point = QPointF(x, 0)
        item = canvas.services.selection.item_at_scene_pos(point)
        assert (item.data(0), item.data(1)) == (kind, 1)
        QTest.mouseClick(
            canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(point)
        )

    click(40, "atom")
    assert snapshot() == before
    history.verify_stack_snapshot(stacks)
    bond = canvas.model.bonds[1]
    reversed_ends = (bond.b, bond.a)
    click(140, "bond")
    bond = canvas.model.bonds[1]
    assert (bond.a, bond.b) == reversed_ends
    after = snapshot()
    history.undo()
    assert snapshot() == before
    history.redo()
    assert snapshot() == after

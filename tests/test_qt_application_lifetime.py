"""Parameterized graphics cases borrow one application, never recreate it."""

import gc
import subprocess
import sys
import weakref

import pytest
from PyQt6 import sip
from PyQt6.QtWidgets import QApplication

from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.features.document_composition import compose_document_state
from tests.subprocess_support import CHILD_TIMEOUT, source_subprocess_env

_applications = []


@pytest.mark.parametrize("iteration", range(3))
def test_application_outlives_graphics_cases(qt_application, iteration):
    gc.collect()
    assert all(reference() is qt_application for reference in _applications)
    _applications.append(weakref.ref(qt_application))
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [{"id": 0, "element": "N", "x": iteration * 10, "y": 0}],
            "bonds": [],
        }
    )
    with offscreen_document_scene(state, command="lifetime-test") as context:
        scene = context.scene
        assert scene.items()
        assert QApplication.instance() is qt_application
    assert sip.isdeleted(scene)
    assert not sip.isdeleted(qt_application)


def test_later_canvases_in_one_process_leave_no_dead_widgets():
    """Run without an outer application, as one command opening several scenes.

    Under a second QApplication, PyQt keeps reporting the deleted viewport and
    scroll bars as alive and can hand them out for new widgets.
    """
    script = """
from PyQt6 import sip
from PyQt6.QtWidgets import QApplication
from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.features.document_composition import compose_document_state

state = compose_document_state(
    {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": [{"id": 0, "element": "N", "x": 0, "y": 0}],
        "bonds": [],
    }
)
for command in ("first", "second", "third"):
    with offscreen_canvas(state, command=command) as (canvas, _):
        children = [
            canvas.viewport(),
            canvas.verticalScrollBar(),
            canvas.horizontalScrollBar(),
        ]
    # Checked without keeping a reference, which would itself keep it alive.
    assert QApplication.instance() is not None, command
    assert sip.isdeleted(canvas), command
    assert all(map(sip.isdeleted, children)), command
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        env=source_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr

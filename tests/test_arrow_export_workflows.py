"""Native arrow-label fitting keeps editable state and shared output consistent."""

import json
from unittest.mock import Mock
from xml.etree import ElementTree as ET

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QImage

from chemvas.bootstrap import document_render
from chemvas.ui.canvas.canvas_document_state import snapshot_canvas_document_state
from chemvas.ui.scene.scene_clipboard_copy_service import (
    copy_selection_to_clipboard_for_canvas,
)
from tests.document_file_helpers import read_document
from tests.native_canvas_support import app as app
from tests.native_canvas_support import canvas as canvas


def _labelled_arrow(canvas):
    arrow = canvas.services.scene_decoration_service.add_arrow(
        QPointF(-40, 0), QPointF(40, 0), "arrow"
    )
    before = snapshot_canvas_document_state(canvas)
    assert canvas.services.scene_decoration_service.set_arrow_labels(
        arrow, {"above": "K_{2}CO_{3}\nDMSO, rt", "below": "\n68%, 96% ee\n"}
    )
    return arrow, before


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_arrow_fit_export_clipboard_and_history(canvas, app, tmp_path, fmt):
    arrow, before = _labelled_arrow(canvas)
    documents = canvas.services.canvas_document_session_service
    after = snapshot_canvas_document_state(canvas)
    geometry = [
        (child, child.pos(), child.boundingRect()) for child in arrow.childItems()
    ]
    history = canvas.services.history_service.state
    stacks = list(history.history), list(history.redo_stack)
    plan = documents.plan_figure_export(sizing="col1")
    output = tmp_path / f"arrow.{fmt}"
    documents.export_figure(str(output), fmt=fmt, sizing="col1", dpi=300)
    assert output.stat().st_size > 0
    if fmt == "png":
        image = QImage(str(output))
        assert image.width() == round(84 / 25.4 * 300)
        painted_rows = [
            y
            for y in range(image.height())
            if any(image.pixelColor(x, y).alpha() for x in range(image.width()))
        ]
        pad = max(2, canvas.renderer.style.bond_line_width * 2)
        expected = pad / plan.source_h * image.height()
        assert painted_rows[0] == pytest.approx(expected, abs=2)
        assert image.height() - 1 - painted_rows[-1] == pytest.approx(expected, abs=2)
    elif fmt == "svg":
        root = ET.fromstring(output.read_bytes())
        assert list(map(float, root.attrib["viewBox"].split())) == pytest.approx(
            [0, 0, plan.out_w_pt, plan.out_h_pt], abs=0.001
        )
    else:
        assert output.read_bytes().startswith(b"%PDF-")
    assert snapshot_canvas_document_state(canvas) == after
    assert (history.history, history.redo_stack) == stacks
    assert [
        (item, item.pos(), item.boundingRect()) for item, _, _ in geometry
    ] == geometry

    canvas.services.selection.select_all()
    selected = set(canvas.scene().selectedItems())
    clipboard = Mock()
    assert copy_selection_to_clipboard_for_canvas(
        canvas,
        clipboard=clipboard,
        payload_provider=canvas.services.scene_clipboard_controller.selection_payload_for_clipboard,
    )
    mime = clipboard.setMimeData.call_args.args[0]
    assert mime.hasImage() and mime.hasFormat("application/pdf")
    clipboard_svg = ET.fromstring(bytes(mime.data("image/svg+xml")))
    assert list(map(float, clipboard_svg.attrib["viewBox"].split())) == pytest.approx(
        [0, 0, plan.source_w, plan.source_h], abs=0.001
    )
    assert snapshot_canvas_document_state(canvas) == after
    assert set(canvas.scene().selectedItems()) == selected
    assert (history.history, history.redo_stack) == stacks
    canvas.services.history_service.undo()
    assert snapshot_canvas_document_state(canvas) == before
    canvas.services.history_service.redo()
    assert snapshot_canvas_document_state(canvas) == after


def test_saved_arrow_has_same_gui_and_cli_fit(canvas, app, tmp_path, capsys):
    _labelled_arrow(canvas)
    documents = canvas.services.canvas_document_session_service
    before = snapshot_canvas_document_state(canvas)
    source = tmp_path / "arrow.cdxml"
    documents.save_to_file(str(source))
    source_bytes = source.read_bytes()
    gui_png, cli_png = tmp_path / "gui.png", tmp_path / "cli.png"
    documents.export_figure(str(gui_png), fmt="png", sizing="col1", dpi=300)
    assert (
        document_render.run(
            [
                "render-document",
                str(source),
                "--output",
                str(cli_png),
                "--width-mm",
                "84",
                "--dpi",
                "300",
                "--background",
                "transparent",
            ]
        )
        == 0
    )
    assert (
        json.loads(capsys.readouterr().out)["format"]
        == "chemvas-document-render-report"
    )
    assert QImage(str(gui_png)) == QImage(str(cli_png))
    assert source.read_bytes() == source_bytes
    assert read_document(source).state == json.loads(json.dumps(before))
    documents.apply_state(read_document(source).state)
    assert snapshot_canvas_document_state(canvas) == before


@pytest.mark.parametrize("scope", ["sheet", "selection"])
def test_arrow_cdxml_exports_visible_conditions_once(canvas, app, tmp_path, scope):
    arrow, _ = _labelled_arrow(canvas)
    documents = canvas.services.canvas_document_session_service
    before = snapshot_canvas_document_state(canvas)
    arrow.setSelected(True)
    output = tmp_path / "conditions.cdxml"
    documents.export_figure(str(output), fmt="cdxml", scope=scope, sizing="col1")
    root = ET.fromstring(output.read_bytes())
    captions = root.findall("page/t")
    assert ["".join(t.itertext()) for t in captions] == [
        "K",
        "2",
        "CO",
        "3",
        "DMSO, rt",
        "68%, 96% ee",
    ]
    assert [s.text for t in captions for s in t.findall("s[@face='32']")] == ["2", "3"]
    shaft_y = float(root.find("page/group/arrow").get("Tail3D").split()[1])
    ys = [float(t.get("p").split()[1]) for t in captions]
    assert max(ys[:4]) < ys[4] < shaft_y < ys[5]
    assert snapshot_canvas_document_state(canvas) == before
    working = tmp_path / "editable.cdxml"
    documents.save_to_file(str(working))
    page = ET.fromstring(working.read_bytes()).find("page")
    assert len(page.findall("embeddedobject")) == 1
    assert not page.findall("t")
    documents.apply_state(read_document(working).state)
    assert snapshot_canvas_document_state(canvas) == before


@pytest.mark.parametrize("failure", ["hidden", "orphan", "duplicate", "italic"])
def test_arrow_cdxml_rejects_damaged_or_unsupported_labels(
    canvas, app, tmp_path, failure
):
    from chemvas.ui.export.export_cdxml import CdxmlUnsupportedObjectError

    arrow, _ = _labelled_arrow(canvas)
    child, other = arrow.childItems()
    if failure == "hidden":
        child.hide()
    elif failure == "orphan":
        child.setParentItem(None)
        arrow.hide()
    elif failure == "duplicate":
        child.setData(1, other.data(1))
    else:
        child.setHtml("<i>unsupported</i>")
    output = tmp_path / "conditions.cdxml"
    with pytest.raises(CdxmlUnsupportedObjectError, match="arrow|italic"):
        canvas.services.canvas_document_session_service.export_figure(
            str(output), fmt="cdxml"
        )
    assert not output.exists()

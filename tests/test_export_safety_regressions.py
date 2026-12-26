from __future__ import annotations

import base64
import io
import math
import re
from unittest.mock import Mock
from xml.etree import ElementTree as ET

import pytest
from PIL import Image, PngImagePlugin
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QImage, QPen
from PyQt6.QtWidgets import QApplication, QGraphicsScene

from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.domain.document import AnnotationCollection, image_state_from_bytes
from chemvas.features.document_composition import compose_document_state
from chemvas.features.document_files import read_document
from chemvas.features.export import ExportPlan
from chemvas.ui.annotations.items import ImageItem
from chemvas.ui.export.export_render_service import (
    export_scene,
    render_scene_to_pdf_bytes,
    render_scene_to_svg_bytes,
)
from chemvas.ui.export.export_scope import content_bounds, export_item_closure
from chemvas.ui.export.export_vector import pdf_page_size


@pytest.fixture(scope="module", autouse=True)
def application():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def _state(atoms=()):
    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": list(atoms),
            "bonds": [],
        }
    )


@pytest.mark.parametrize("fail_render", [False, True])
def test_saving_overlapping_orbitals_keeps_selection_and_opacity(
    tmp_path, monkeypatch, fail_render
):
    with offscreen_canvas(_state(), command="orbital-save") as (canvas, service):
        scene = canvas.scene()
        canvas.services.tool_mode_controller.set_orbital_type("s")
        add = canvas.services.scene_decoration_service.add_orbital
        left = add(QPointF(0, 0))
        right = add(QPointF(5, 0))
        right.setOpacity(0.625)
        scene.clearSelection()
        reference = tmp_path / "reference.cdxml"
        service.save_to_file(str(reference))
        left.setSelected(True)
        right.setSelected(True)
        changes = []
        scene.selectionChanged.connect(lambda: changes.append(True))
        selected = tmp_path / "selected.cdxml"
        if fail_render:

            def fail(*args, **kwargs):
                raise RuntimeError("projection failed")

            monkeypatch.setattr(scene, "render", fail)
            with pytest.raises(RuntimeError, match="projection failed"):
                service.save_to_file(str(selected))
        else:
            service.save_to_file(str(selected))

            def previews(path):
                return [
                    item.attrib["PNG"] for item in ET.parse(path).iter("embeddedobject")
                ]

            assert len(previews(reference)) == 2
            assert previews(selected) == previews(reference)
        assert set(scene.selectedItems()) == {left, right}
        assert not changes
        assert left.opacity() == 1.0 and right.opacity() == 0.625


@pytest.mark.parametrize("scope", ["sheet", "selection"])
def test_selected_orbital_exports_without_a_selection_rectangle(tmp_path, scope):
    with offscreen_canvas(_state(), command="orbital-export") as (canvas, service):
        canvas.services.tool_mode_controller.set_orbital_type("p")
        orbital = canvas.services.scene_decoration_service.add_orbital(QPointF(0, 0))
        clean = tmp_path / "unselected.png"
        selected = tmp_path / "selected.png"
        service.export_figure(str(clean), fmt="png")
        orbital.setSelected(True)
        service.export_figure(str(selected), fmt="png", scope=scope)
        assert orbital.isSelected()
        with Image.open(clean) as reference, Image.open(selected) as result:
            assert reference.getbbox() is not None
            assert result == reference


@pytest.mark.parametrize(
    "kind,angle",
    # At a small angle the nodal line extends past both lobes.
    [("s", 45), ("sp3", 45), ("mo_antibonding", 3)],
)
def test_rotated_orbital_bounds_follow_ink_in_exports_and_copy(tmp_path, kind, angle):
    with offscreen_canvas(_state(), command="orbital-export") as (canvas, service):
        services = canvas.services
        services.tool_mode_controller.set_orbital_type(kind)
        orbital = services.scene_decoration_service.add_orbital(QPointF(45, -30))
        orbital.apply_orbital_state({"scale": 1.75})
        services.geometry_controller.set_bond_length(30)
        orbital.setSelected(True)
        before = service.plan_figure_export()
        services.scene_transform_controller.rotate_selected_items(angle)
        assert orbital.rotation() == angle
        assert content_bounds(export_item_closure([orbital])) == content_bounds(
            [orbital]
        )
        state = service.snapshot_state()
        output = tmp_path / "orbital.png"
        plan = service.export_figure(str(output), fmt="png", dpi=150, sizing="col1")
        if kind == "s":
            # A round orbital keeps its diameter when rotated.
            assert plan.source_w == pytest.approx(before.source_w, abs=0.01)
        with Image.open(output) as image:
            left, top, right, bottom = image.getbbox()
            margin = max(2, canvas.renderer.style.bond_line_width * 2)
            pixels = margin * image.width / plan.source_w
            assert (
                left,
                top,
                image.width - right,
                image.height - bottom,
            ) == pytest.approx([pixels] * 4, abs=2)
            selection = tmp_path / "selection.png"
            selected = service.export_figure(
                str(selection), fmt="png", dpi=150, sizing="col1", scope="selection"
            )
            assert selected == plan
            with Image.open(selection) as copied:
                assert copied == image

        assert services.scene_clipboard_controller.copy_selection_to_clipboard()
        mime = QApplication.clipboard().mimeData()
        svg = ET.fromstring(bytes(mime.data("image/svg+xml")))
        assert list(map(float, svg.attrib["viewBox"].split())) == pytest.approx(
            [0, 0, plan.source_w, plan.source_h], abs=0.001
        )
        scale = max(1.0, canvas.devicePixelRatioF())
        assert mime.imageData().width() == math.ceil(plan.source_w * scale)
        assert mime.imageData().height() == math.ceil(plan.source_h * scale)
        assert orbital.isSelected() and service.snapshot_state() == state
        path = tmp_path / "orbital.cdxml"
        service.save_to_file(str(path))
        service.apply_state(read_document(path).state)
        assert service.snapshot_state()["orbitals"] == state["orbitals"]
        restored = service.plan_figure_export(sizing="col1")
        assert (restored.source_w, restored.source_h) == pytest.approx(
            (plan.source_w, plan.source_h)
        )


@pytest.mark.parametrize("image_format", ["PNG", "JPEG"])
@pytest.mark.parametrize("sink", ["clipboard", "plain"])
def test_svg_render_strips_image_text_but_keeps_pixels_and_document_source(
    tmp_path, image_format, sink
):
    source = io.BytesIO()
    pixels = Image.new("RGBA", (16, 12), (17, 83, 219, 128))
    if image_format == "PNG":
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Author", "synthetic-author")
        metadata.add_text("Comment", "/synthetic/private/figure", zip=True)
        metadata.add_itxt("Description", "synthetic-text", zip=True)
        pixels.save(source, format="PNG", pnginfo=metadata)
    else:
        pixels.convert("RGB").save(
            source, format="JPEG", comment=b"synthetic-private-comment"
        )
    data = source.getvalue()
    original = QImage.fromData(data)
    assert original.textKeys(), "The regression needs a metadata-bearing source"
    state = _state()
    state["images"] = [image_state_from_bytes(data)]
    with offscreen_canvas(state, command="export-metadata-test") as (canvas, service):
        if sink == "clipboard":
            items = [
                item for item in canvas.scene().items() if isinstance(item, ImageItem)
            ]
            svg = render_scene_to_svg_bytes(
                canvas.scene(), source=QRectF(0, 0, 16, 12), items=items
            )
        else:
            path = tmp_path / "figure.svg"
            service.export_figure(str(path))
            svg = path.read_bytes()
        assert service.snapshot_state()["images"] == state["images"]
    embedded = ET.fromstring(svg).find(".//{http://www.w3.org/2000/svg}image")
    assert embedded is not None
    href = embedded.attrib["{http://www.w3.org/1999/xlink}href"]
    decoded = QImage.fromData(base64.b64decode(href.split(",", 1)[1]))
    assert decoded.textKeys() == []
    assert decoded.size() == original.size()
    for y in range(original.height()):
        for x in range(original.width()):
            assert decoded.pixelColor(x, y) == original.pixelColor(x, y)


@pytest.mark.parametrize("fmt", ["png", "tiff", "svg", "pdf"])
@pytest.mark.parametrize("existing", [False, True])
def test_default_gui_export_checks_budget_before_painting_or_replacing(
    tmp_path, monkeypatch, fmt, existing
):
    state = _state(
        [
            {"id": 0, "element": "O", "x": 0, "y": 0},
            {"id": 1, "element": "N", "x": 100000, "y": 0},
        ]
    )
    output = tmp_path / f"figure.{fmt}"
    if existing:
        output.write_bytes(b"existing figure")

    def unexpected_paint(*args, **kwargs):
        pytest.fail("over-budget export reached the painter")

    monkeypatch.setattr(
        "chemvas.ui.export.figure_export_service.render_export_plan",
        unexpected_paint,
    )
    with offscreen_canvas(state, command="export-budget-test") as (_canvas, service):
        with pytest.raises(ValueError, match="14400 points"):
            service.export_figure(str(output), fmt=fmt)
    assert (
        output.read_bytes() == b"existing figure" if existing else not output.exists()
    )
    assert list(tmp_path.iterdir()) == ([output] if existing else [])


@pytest.mark.parametrize("sizing", ["bond", "col1", "col2"])
def test_gui_export_checks_tall_column_and_raster_limits(tmp_path, monkeypatch, sizing):
    state = _state(
        [
            {"id": 0, "element": "O", "x": 0, "y": 0},
            {"id": 1, "element": "N", "x": 0, "y": 5000},
        ]
    )
    monkeypatch.setattr(
        "chemvas.ui.export.figure_export_service.render_export_plan",
        lambda *args, **kwargs: pytest.fail("over-budget raster reached painting"),
    )
    with offscreen_canvas(state, command="export-budget-test") as (_canvas, service):
        with pytest.raises(ValueError, match="limit|14400 points"):
            service.export_figure(str(tmp_path / "tall.png"), fmt="png", sizing=sizing)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("width", "height", "expected"),
    [
        (422.9, 597.9, (423, 598)),
        (423.6, 598.6, (424, 599)),
        (596, 843, (596, 843)),
        (614.6, 794.6, (615, 795)),
    ],
)
def test_pdf_uses_custom_whole_point_page_without_standard_paper_snap(
    width, height, expected
):
    plan = ExportPlan(
        source_x=0,
        source_y=0,
        source_w=width,
        source_h=height,
        out_w_pt=width,
        out_h_pt=height,
    )
    page = pdf_page_size(plan).sizePoints()
    assert (page.width(), page.height()) == expected
    scene = QGraphicsScene()
    scene.addRect(QRectF(0, 0, width, height))
    data = render_scene_to_pdf_bytes(
        scene, source=QRectF(0, 0, width, height), items=scene.items()
    )
    match = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    assert match is not None
    assert tuple(float(value) for value in match.groups()) == expected


@pytest.mark.parametrize("sink", ["clipboard", "file"])
def test_pdf_paint_target_fits_actual_page_after_rounding(tmp_path, monkeypatch, sink):
    from chemvas.ui.export import export_vector as vector

    scene = QGraphicsScene()
    rect = QRectF(0, 0, 422.4, 597.4)
    scene.addRect(rect, QPen(Qt.PenStyle.NoPen))
    targets = []
    paint = vector.paint_scene_region

    def observed_paint(painter, source_scene, plan, width, height, background):
        targets.append((width, height))
        return paint(painter, source_scene, plan, width, height, background)

    monkeypatch.setattr(vector, "paint_scene_region", observed_paint)
    if sink == "clipboard":
        render_scene_to_pdf_bytes(scene, source=rect, items=scene.items())
    else:
        export_scene(
            scene,
            str(tmp_path / "figure.pdf"),
            fmt="pdf",
            margin=0,
            dpi=72,
            items=scene.items(),
        )
    assert targets == [(422, 597)]


@pytest.mark.parametrize("mode", ["P", "I;16"])
def test_metadata_scrub_preserves_palette_and_high_bit_depth(mode):
    source = io.BytesIO()
    image = Image.new(mode, (4, 2))
    if mode == "P":
        image.putpalette([17, 83, 219, 201, 31, 54] + [0] * (768 - 6))
        image.putpixel((1, 1), 1)
    else:
        image.putpixel((1, 1), 12345)
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Author", "synthetic-private")
    image.save(source, format="PNG", pnginfo=metadata)
    data = source.getvalue()
    original = QImage.fromData(data)
    item = ImageItem(image_state_from_bytes(data), document=AnnotationCollection())
    rendered = item.image()
    assert rendered.textKeys() == []
    assert rendered.format() == original.format()
    assert rendered.colorTable() == original.colorTable()
    assert rendered.colorSpace() == original.colorSpace()
    for y in range(original.height()):
        for x in range(original.width()):
            assert rendered.pixelColor(x, y) == original.pixelColor(x, y)
    assert base64.b64decode(item.image_state()["data_base64"]) == data


def test_failed_metadata_pixel_copy_rejects_instead_of_loading_a_blank_image(
    monkeypatch,
):
    source = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Author", "synthetic-author")
    Image.new("RGB", (4, 4), "blue").save(source, format="PNG", pnginfo=metadata)
    data = source.getvalue()
    assert not QImage.fromData(data).isNull()
    constructor = Mock(return_value=QImage())
    constructor.fromData = QImage.fromData
    monkeypatch.setattr("chemvas.ui.annotations.items.QImage", constructor)
    with pytest.raises(ValueError, match="pixels could not be copied"):
        ImageItem(image_state_from_bytes(data), document=AnnotationCollection())

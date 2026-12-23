"""Export a verified route as filled vector paths in the Chemvas scene."""

import math
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QPainterPath, QPainterPathStroker, QPen
from route_connectors import connectors
from route_publication import _ports
from scheme_guard import _load, _page_origin, _parse_3d_attr

from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.ui.canvas.graphics_items import note_paint_scene_path
from chemvas.ui.export.export_guard_service import validate_export_budget
from chemvas.ui.export.export_readability_service import assess_export_readability
from chemvas.ui.export.figure_export_service import FigureExportService


class IntersectionError(ValueError):
    """A routed line crosses a free note or an unrelated route."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _connector_path(segments, origin):
    """Build one continuous shaft in scene coordinates, retaining circular bends."""
    if not segments:
        raise ValueError("Missing native connector segments")

    def point(segment, attr):
        x, y, _ = _parse_3d_attr(segment[attr], attr)
        return QPointF(x - origin[0], y - origin[1])

    shaft = QPainterPath(point(segments[0], "Tail3D"))
    head = QPainterPath()
    for segment in segments:
        end = point(segment, "Head3D")
        if "AngularSize" in segment:
            center = point(segment, "Center3D")
            delta = point(segment, "Tail3D") - center
            radius = math.hypot(delta.x(), delta.y())
            bounds = QRectF(0, 0, 2 * radius, 2 * radius)
            bounds.moveCenter(center)
            start = math.degrees(math.atan2(-delta.y(), delta.x()))
            shaft.arcTo(bounds, start, float(segment["AngularSize"]))
        elif segment.get("ArrowheadHead") == "Full":
            # Terminal lines run to the right. Head dimensions are hundredths
            # of the normal line width, even when the shaft is bold.
            unit = float(segment["LineWidth"]) / 100
            base = end - QPointF(unit * float(segment["HeadSize"]), 0)
            offset = QPointF(0, unit * float(segment["ArrowheadWidth"]))
            shaft.lineTo(base)
            head.moveTo(base - offset)
            head.lineTo(end)
            head.lineTo(base + offset)
            head.closeSubpath()
        else:
            shaft.lineTo(end)

    stroker = QPainterPathStroker()
    stroker.setWidth(float(segments[0]["BoldWidth"]))
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    shape = stroker.createStroke(shaft)
    shape.setFillRule(Qt.FillRule.WindingFill)
    shape.addPath(head)
    return shape


def vector(path: Path, plan: dict, limits: dict) -> tuple[bytes, dict]:
    """Return SVG and the font assessment for the same physical export size."""
    state, root = _load(path)
    pages = root.findall("page")
    if len(pages) != 1:
        raise ValueError("Expected one route page")
    origin = _page_origin(pages[0])
    bond = float(root.get("BondLength", "0"))
    if not math.isfinite(bond) or bond <= 0:
        raise ValueError("Expected a positive native bond length")
    routes = connectors(_ports(state, plan, origin, bond), bond)

    with offscreen_document_scene(state, command="repair-route") as context:
        notes = [note_paint_scene_path(item) for item in context.state.note_items()]
        arrows = context.state.arrow_items()
        edges = sorted(plan["edges"], key=lambda edge: edge["arrow"])
        painted = []
        for i, (item, segments) in enumerate(zip(arrows, routes, strict=True)):
            shape = _connector_path(segments, origin)
            for j, note in enumerate(notes):
                if shape.intersects(note):
                    raise IntersectionError(
                        "text-arrow-overlap", f"Arrow {i} intersects note {j}"
                    )
            for j, previous in enumerate(painted):
                if any(edges[j][key] == edges[i][key] for key in ("from", "to")):
                    continue
                if shape.intersects(previous):
                    raise IntersectionError(
                        "arrow-arrow-overlap", f"Unrelated arrows {j} and {i} intersect"
                    )
            painted.append(shape)
            color = item.pen().color()
            item.setPath(item.mapFromScene(shape))
            item.setPen(QPen(Qt.PenStyle.NoPen))
            item.setBrush(QBrush(color))

        dpi = 300
        with tempfile.TemporaryDirectory(prefix="chemvas-route-") as directory:
            output = Path(directory) / "route.svg"
            export_plan = FigureExportService(context).export_figure(
                str(output),
                fmt="svg",
                scope="sheet",
                dpi=dpi,
                background="white",
                sizing="bond",
                target_width_mm=limits["width_mm"],
                max_height_mm=limits["max_height_mm"],
            )
            svg = output.read_bytes()
        if any(
            el.tag.rsplit("}", 1)[-1] == "image" for el in ET.fromstring(svg).iter()
        ):
            raise ValueError("Route SVG contains an embedded image")

        width, height = validate_export_budget(
            export_plan, output_format="svg", dpi=dpi
        )
        readability = assess_export_readability(
            context,
            export_plan,
            minimum_font_pt=limits["min_font_pt"],
            output_format="svg",
            dpi=dpi,
            width_pixels=width,
            height_pixels=height,
        )
        return svg, readability

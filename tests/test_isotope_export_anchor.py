"""Check CDXML isotope endpoints against the actual element draw calls."""

import xml.etree.ElementTree as ET
from unittest.mock import Mock

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QFontMetricsF, QPainter
from PyQt6.QtWidgets import QStyleOptionGraphicsItem

from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.domain.document import Atom, Bond
from chemvas.ui.export.export_cdxml import serialize_cdxml
from tests.test_cdxml_export import _resolved_export, _simple_state, _top_nodes

pytestmark = pytest.mark.usefixtures("qt_application")


def _painted_carbon_endpoint(item):
    painter = Mock(spec=QPainter)
    item.paint(painter, QStyleOptionGraphicsItem())
    (origin,) = [
        call.args[0] for call in painter.drawText.call_args_list if call.args[1] == "C"
    ]
    advance = QFontMetricsF(item.font()).horizontalAdvance("C")
    return item.mapToScene(origin + QPointF(advance, 0))


@pytest.mark.parametrize("spacing", [60.0, 20.0])
def test_isotope_caption_follows_painted_carbon_across_neighbors(spacing):
    state = _simple_state(
        atoms={i: Atom("13C", i * spacing, 0.0, explicit_label=True) for i in range(3)},
        bonds=[Bond(0, 1), Bond(1, 2)],
    )
    with offscreen_document_scene(state, command="test-isotope-anchor") as context:
        items, plan = _resolved_export(context)
        root = ET.fromstring(serialize_cdxml(context, items, plan))
        scale = plan.out_w_pt / plan.source_w
        labels = context.state.atom_graphics_state.atom_items
        offsets = []
        for i, node in enumerate(sorted(_top_nodes(root), key=_node_x)):
            caption = node.find("t")
            assert caption.get("Justification") == "Right"
            assert caption.get("LabelJustification") == "Right"
            nx, ny = map(float, node.attrib["p"].split())
            tx, ty = map(float, caption.attrib["p"].split())
            endpoint = _painted_carbon_endpoint(labels[i])
            atom = context.model.atoms[i]
            expected = (
                (endpoint.x() - atom.x) * scale,
                (endpoint.y() - atom.y) * scale,
            )
            offsets.append((tx - nx, ty - ny))
            assert offsets[-1] == pytest.approx(expected, abs=1e-6)

        if spacing == 60.0:
            # Equal scales and single bonds isolate the effect of mass placement.
            # Qt snaps glyph outlines to 1/64 of a scene pixel.
            tolerance = scale / 64
            assert offsets[0] == pytest.approx(offsets[1], abs=tolerance)
            assert offsets[2] == pytest.approx(offsets[1], abs=tolerance)


def _node_x(node):
    return float(node.attrib["p"].split()[0])

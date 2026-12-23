"""Native CDXML export of single ``wavy`` bonds as ``Display="Wavy"``."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from chemvas.bootstrap.document_cli_shared import (
    offscreen_canvas,
    offscreen_document_scene,
)
from chemvas.domain.document import (
    Atom,
    Bond,
    MoleculeModel,
    deserialize_model_state,
    serialize_model_state,
    serialize_settings,
)
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.document_files import read_document
from chemvas.ui.export.export_cdxml import (
    CdxmlUnsupportedObjectError,
    preflight_cdxml,
    serialize_cdxml,
)
from chemvas.ui.export.figure_export_service import FigureExportService

pytestmark = pytest.mark.usefixtures("qt_application")


def _state(bonds: list[Bond]) -> dict[str, Any]:
    model = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, 0.0),
            1: Atom("C", 40.0, 20.0),
            2: Atom("O", 80.0, 20.0),
        },
        bonds=bonds,
    )
    return {
        "model": serialize_model_state(model),
        "ring_fills": [],
        "notes": [],
        "marks": [],
        "arrows": [],
        "ts_brackets": [],
        "shapes": [],
        "orbitals": [],
        "settings": serialize_settings(
            bond_length_px=20.0,
            arrow_line_width=1.5,
            arrow_head_scale=0.4,
            orbital_phase_enabled=True,
            text_font_size=12,
            text_font_weight=400,
            text_italic=False,
            sheet_size="A4",
            sheet_orientation="portrait",
        ),
        "last_smiles_input": None,
    }


def _export(state: dict[str, Any]) -> bytes:
    with offscreen_document_scene(state, command="test-wavy-cdxml") as context:
        service = FigureExportService(context)
        items, plan = service._resolve_figure_export(
            scope="sheet",
            selection=None,
            sizing="custom",
            target_width_mm=170.0,
        )
        preflight_cdxml(context, items, plan)
        return serialize_cdxml(context, items, plan)


def _styles(state: dict[str, Any]) -> list[tuple[int, int, int, str]]:
    return [
        (bond.a, bond.b, bond.order, bond.style)
        for bond in deserialize_model_state(state["model"]).bonds
        if bond is not None
    ]


def test_wavy_bond_exports_native_wavy_display_and_reads_back():
    state = _state([Bond(0, 1, style="wavy"), Bond(1, 2)])
    root = ET.fromstring(_export(state))
    nodes = root.findall(".//fragment/n")
    wavy, plain = root.findall(".//fragment/b")
    assert wavy.get("Display") == "Wavy" and wavy.get("Order") == "1"
    assert (wavy.get("B"), wavy.get("E")) == (nodes[0].get("id"), nodes[1].get("id"))
    assert plain.get("Display") is None
    assert root.findall(".//graphic") == []

    loaded = parse_cdxml_document(_export(state)).state
    assert _styles(loaded) == [(0, 1, 1, "wavy"), (1, 2, 1, "single")]


def test_wavy_bond_keeps_stored_direction():
    state = _state([Bond(1, 0, style="wavy")])
    root = ET.fromstring(_export(state))
    nodes = root.findall(".//fragment/n")
    (wavy,) = root.findall(".//fragment/b")
    assert (wavy.get("B"), wavy.get("E")) == (nodes[1].get("id"), nodes[0].get("id"))
    loaded = parse_cdxml_document(_export(state)).state
    assert _styles(loaded) == [(1, 0, 1, "wavy")]


def test_wavy_bond_save_and_open_roundtrip(tmp_path):
    state = _state([Bond(0, 1, style="wavy", color="#cc2200"), Bond(1, 2)])
    with offscreen_canvas(state, command="test-wavy-save") as (canvas, service):
        before = _styles(service.snapshot_state())
        path = tmp_path / "wavy.cdxml"
        service.save_to_file(str(path))
        raw = path.read_bytes()
        bonds = ET.fromstring(raw).findall(".//fragment/b")
        assert [b.get("Display") for b in bonds] == ["Wavy", None]
        assert before[0][3] == "wavy"

        loaded = read_document(path)
        assert _styles(loaded.state) == before
        service.apply_state(loaded.state)
        assert _styles(service.snapshot_state()) == before

        # The native projection alone, without the editable snapshot, agrees.
        native = raw[: raw.rfind(b"\n<!-- ChemvasDocument:")]
        assert _styles(parse_cdxml_document(native).state) == before


@pytest.mark.parametrize("order", [True, 1.0, 0, 2, 3])
def test_wavy_bond_refuses_non_exact_single_order(tmp_path, order):
    state = _state([Bond(0, 1, style="wavy")])
    with offscreen_document_scene(state, command="test-wavy-cdxml") as context:
        context.model.bonds[0].order = order
        with pytest.raises(CdxmlUnsupportedObjectError, match="exact integer"):
            FigureExportService(context).export_figure(
                str(tmp_path / "wavy.cdxml"), fmt="cdxml"
            )


def test_double_either_remains_refused():
    state = _state([Bond(0, 1, order=2, style="double_either")])
    with pytest.raises(CdxmlUnsupportedObjectError, match="no proved"):
        _export(state)

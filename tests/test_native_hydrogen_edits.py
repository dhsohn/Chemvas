"""An edit must never leave an explicit OH or NH2 on incompatible bonds."""

import xml.etree.ElementTree as ET

import pytest

from tests.test_mixed_working_paste import views as views
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_direct_edits import (
    ORIGINS,
    TOOLS,
    _atom_at_right,
    _document,
    _Probe,
    _relabel,
)
from tests.test_native_structure_clipboard import _open, _paste
from tests.test_native_structure_growth import _grow


@ORIGINS
@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
def test_growth_requires_explicit_relabel(
    views, tmp_path, paste, tool, label, number, count
):
    view = _document(views, _carbon_bond(label, number, count), paste)
    probe = _Probe(view)
    _grow(view, _atom_at_right(view), tool)
    probe.refused("hydrogen label")
    path = tmp_path / "original.cdxml"
    probe.session.save_to_file(str(path))
    assert (
        ET.parse(path).find(f".//n[@Element='{number}']").get("NumHydrogens") == count
    )
    other = views[0]
    _open(other, path.read_bytes())
    assert _copy(other)["native_structure"]


@pytest.mark.parametrize(
    "label,number,count,symbol", [("OH", "8", "1", "O"), ("NH2", "7", "2", "N")]
)
def test_explicit_element_allows_growth_and_transfer(
    views, tmp_path, label, number, count, symbol
):
    source, target = views
    session = _open(source, _carbon_bond(label, number, count))
    _relabel(source, 1, symbol)
    assert _grow(source, 1, "sprout") is not None
    path = tmp_path / "grown.cdxml"
    session.save_to_file(str(path))
    assert ET.parse(path).find(".//n[@id='4']").get("NumHydrogens") is None
    _open(source, path.read_bytes())
    assert _paste(target, _copy(source))
    assert len(target.model.atoms) == 3


@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
def test_first_single_bond_retains_written_count(views, tmp_path, label, number, count):
    source, target = views
    root = ET.fromstring(_carbon_bond(label, number, count))
    fragment = root.find("./page/fragment")
    fragment.remove(fragment.find("b"))
    session = _open(source, ET.tostring(root))
    assert _grow(source, 1, "sprout") is not None
    path = tmp_path / "first.cdxml"
    session.save_to_file(str(path))
    assert ET.parse(path).find(".//n[@id='4']").get("NumHydrogens") == count
    assert _paste(target, _copy(source))
    assert _copy(target)["native_structure"]


def test_native_charged_nh2_is_not_a_neutral_shorthand(views, tmp_path):
    source, _ = views
    raw = (
        _carbon_bond("NH2", "7", "2")
        .replace(b'Element="7"', b'Element="7" Charge="1"')
        .replace(b'<b id="5"', b'<b id="5" Order="2"')
    )
    session = _open(source, raw)
    source.services.selection.restore_ids({0}, set())
    assert source.services.scene_delete_controller.delete_selected_items()
    path = tmp_path / "charged.cdxml"
    session.save_to_file(str(path))
    assert ET.parse(path).find(".//n[@id='4']").get("Charge") == "1"


def test_cannot_charge_written_neutral_hydrogen_label(views):
    view = _document(views, _carbon_bond("OH", "8", "1"), False)
    probe = _Probe(view)
    view.services.canvas_mark_scene_service.change_charge_for_atom(1, 1)
    probe.refused("must be neutral")

"""Native stereo depends on intact structures, hydrogen counts on local chemistry."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from unittest.mock import patch

import pytest

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.domain.document.clipboard_structure import BOND_METRICS
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from tests.canvas_factory import build_canvas_view
from tests.test_cdxml_stereo_descriptors import NATIVE
from tests.test_native_structure_clipboard import OMe, _open, _paste


@pytest.fixture
def views(qt_application):
    pair = build_canvas_view(), build_canvas_view()
    yield pair
    for view in pair:
        view.close()
        view.deleteLater()
    qt_application.processEvents()


ORDINARY = NATIVE.replace(b'AS="R"', b'NumHydrogens="0" AS="R"').replace(
    b'Element="8"', b'Element="8" NumHydrogens="1"'
)
CHARGED = ORDINARY.replace(b'Element="8"', b'Element="8" Charge="-1"')
NESTED = (
    OMe.replace(b'AtomID="1"', b'AtomID="1" NumHydrogens="3" AS="S"')
    .replace(b'NodeType="Fragment"', b'NodeType="Fragment" NumHydrogens="0" AS="N"')
    .replace(b'Element="8"', b'Element="8" AS="R" CIP="R"')
    .replace(b'id="10"', b'id="10" BS="N"')
    .replace(b'id="12"', b'id="12" BS="Z" CIP="Z"')
)


def _bond_descriptors(data):
    """Isolate chemistry from the dimensions copied on every native bond."""
    presentation = {*BOND_METRICS, "DoublePosition"}
    return {
        pair: {k: v for k, v in attrs.items() if k not in presentation}
        for pair, attrs in data.get("bond_attributes", {}).items()
        if attrs.keys() - presentation
    }


def _copy(view):
    view.services.selection.select_all()
    return json.loads(
        json.dumps(
            view.services.scene_clipboard_controller.selection_payload_for_clipboard()
        )
    )


def _carbon_bond(label, number, count):
    return (
        '<CDXML><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
        '<n id="3" p="100 100"/>'
        f'<n id="4" p="120 100" Element="{number}" NumHydrogens="{count}">'
        f"<t><s>{label}</s></t></n>"
        '<b id="5" B="3" E="4"/></fragment></page></CDXML>'
    ).encode()


@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
@pytest.mark.parametrize("existing", [False, True])
def test_neutral_hydrogen_labels_survive_native_paste(
    views, label, number, count, existing
):
    source, target = views
    if existing:
        # Load a working document with a rendered bond, without native bindings.
        working = parse_cdxml_document(_carbon_bond(label, number, count)).state
        del working["cdxml_source"]
        target.services.canvas_document_session_service.apply_state(working)
        _open(source, _carbon_bond("O", "8", "1"))
    else:
        _open(source, _carbon_bond(label, number, count))
    assert _paste(target, _copy(source))
    state = target.services.canvas_document_session_service.snapshot_state()
    saved = update_native_document(state)
    labels = {
        "".join(node.itertext()): (node.get("Element"), node.get("NumHydrogens"))
        for node in ET.fromstring(saved).iter("n")
        if node.find("t") is not None
    }
    assert labels[label] == (number, count)
    if existing:
        assert labels["O"] == ("8", "1")
    reopened = parse_cdxml_document(saved).state
    assert label in {a["element"] for a in reopened["model"]["atoms"].values()}


def _attributes(root):
    return sorted(
        (node.tag, k, v)
        for node in root.iter()
        for k, v in node.attrib.items()
        if k in ("AS", "BS", "CIP", "NumHydrogens", "Charge")
    )


@pytest.mark.parametrize(
    "raw",
    [
        ORDINARY,
        CHARGED,
        NESTED,
        NESTED.replace(b'AtomID="1"', b'AtomID="1" Charge="1"'),
        ORDINARY.replace(b'Order="2"', b'Order="1.5"'),
    ],
)
def test_attributes_follow_paste_history_and_native_save(views, tmp_path, raw):
    source, target = views
    _open(source, raw)
    payload = _copy(source)
    expected = _attributes(ET.fromstring(raw))
    destination = target.services.canvas_document_session_service
    before = destination.snapshot_state()
    assert _paste(target, payload)
    after = destination.snapshot_state()
    history = target.services.history_service
    history.undo()
    assert destination.snapshot_state() == before
    history.redo()
    assert destination.snapshot_state() == after
    assert _attributes(ET.fromstring(update_native_document(after))) == expected
    again = _copy(target)
    history.undo()
    assert _paste(target, again)
    path = tmp_path / "attributes.cdxml"
    destination.save_to_file(str(path))
    root = ET.fromstring(path.read_bytes())
    assert _attributes(root) == expected
    reopened = parse_cdxml_document(ET.tostring(root)).state
    assert _attributes(ET.fromstring(update_native_document(reopened))) == expected


@pytest.mark.parametrize(
    "field,key,attrs",
    [
        ("atom_attributes", "0", {"NumHydrogens": False}),
        ("atom_attributes", "0", {"NumHydrogens": 256}),
        ("atom_attributes", "0", {"NumHydrogens": -1}),
        ("atom_attributes", "99", {"AS": "R"}),
        ("atom_attributes", "0", {"BS": "N"}),
        ("atom_attributes", "0", {"CIP": "<xml>"}),
        ("bond_attributes", "0:1", {"BS": []}),
        ("bond_attributes", "0:5", {"BS": "N"}),
        ("bond_attributes", "0:1", {"Order": "1"}),
    ],
)
def test_reject_invalid_attributes(views, field, key, attrs):
    source, _ = views
    _open(source, ORDINARY)
    payload = _copy(source)
    assert validate_clipboard_selection_payload(payload)
    payload["version"] = 2
    assert not validate_clipboard_selection_payload(payload)
    payload["version"] = 3
    payload["native_structure"][field][key] = attrs
    assert not validate_clipboard_selection_payload(payload)


@pytest.mark.parametrize("edit", ["partial", "move", "bond", "label"])
def test_remote_edits_drop_stereo_but_keep_local_hydrogens(views, edit):
    source, _ = views
    state = parse_cdxml_document(ORDINARY).state
    model = state["model"]
    if edit == "partial":
        model["bonds"].pop(5)
        del model["atoms"][6]
    elif edit == "move":
        model["atoms"][6]["x"] += 1
    elif edit == "bond":
        model["bonds"][5].update(order=2, style="double")
    else:
        model["atoms"][6]["element"] = "F"
    source.services.canvas_document_session_service.apply_state(state)
    data = _copy(source)["native_structure"]
    assert set(data["coordination"]) == {"0", "2"}
    assert data["atom_attributes"] == {
        "0": {"NumHydrogens": 0},
        "1": {"NumHydrogens": 1},
        "7": {"AS": "S", "CIP": "S"},
    }
    assert _bond_descriptors(data) == {"7:8": {"BS": "N"}}
    assert _attributes(ET.fromstring(update_native_document(state))) == [
        ("b", "BS", "N"),
        ("n", "AS", "S"),
        ("n", "CIP", "S"),
        ("n", "NumHydrogens", "0"),
        ("n", "NumHydrogens", "1"),
    ]


@pytest.mark.parametrize("remove", [False, True])
def test_local_bond_edits_clear_only_endpoint_hydrogens(views, remove):
    source, _ = views
    state = parse_cdxml_document(ORDINARY).state
    bonds = state["model"]["bonds"]
    if remove:
        bonds.pop(1)
    else:
        bonds[1].update(order=2, style="double")
    source.services.canvas_document_session_service.apply_state(state)
    data = _copy(source)["native_structure"]
    assert "coordination" not in data
    attrs = data["atom_attributes"]
    assert "0" not in attrs
    assert attrs["1"] == {"NumHydrogens": 1}
    saved = ET.fromstring(update_native_document(state))
    assert saved.find(".//n[@id='10']").get("NumHydrogens") is None
    assert saved.find(".//n[@id='11']").get("NumHydrogens") == "1"


@pytest.mark.parametrize("new_neighbor", [False, True])
def test_selection_boundary_discards_remote_descriptors(views, new_neighbor):
    source, _ = views
    state = parse_cdxml_document(ORDINARY).state
    selected = set(range(9))
    if new_neighbor:
        model = state["model"]
        model["atoms"][9] = dict(model["atoms"][6], x=-40)
        model["next_atom_id"] = 10
        model["bonds"].append(dict(model["bonds"][5], a=0, b=9))
    else:
        selected.remove(2)
    source.services.canvas_document_session_service.apply_state(state)
    with patch(
        "chemvas.ui.scene.scene_clipboard_controller.selected_ids_for",
        return_value=(selected, set()),
    ):
        data = source.services.scene_clipboard_controller.selection_payload_for_clipboard()[
            "native_structure"
        ]
    assert data["atom_attributes"] == {
        "1": {"NumHydrogens": 1},
        "7": {"AS": "S", "CIP": "S"},
    }
    assert set(_bond_descriptors(data)) == {"7:8"}
    assert "0" not in data.get("coordination", {})


def test_removing_pasted_charge_invalidates_attributes(views):
    source, target = views
    _open(source, CHARGED)
    assert _paste(target, _copy(source))
    session = target.services.canvas_document_session_service
    state = session.snapshot_state()
    state["marks"].clear()
    state["cdxml_source"]["items"]["marks"].clear()
    state["model"].pop("atom_annotations", None)
    session.apply_state(state)
    assert _copy(target)["native_structure"]["atom_attributes"] == {
        "0": {"NumHydrogens": 0},
        "7": {"AS": "S", "CIP": "S"},
    }
    assert _attributes(ET.fromstring(update_native_document(state))) == [
        ("b", "BS", "N"),
        ("n", "AS", "S"),
        ("n", "CIP", "S"),
        ("n", "NumHydrogens", "0"),
    ]


def test_presentation_edits_keep_attributes(views):
    source, target = views
    state = parse_cdxml_document(ORDINARY).state
    state["model"]["atoms"][0]["color"] = "#00ff00"
    state["model"]["bonds"][4]["style"] = "double_outer"
    source.services.canvas_document_session_service.apply_state(state)
    assert _paste(target, _copy(source))
    saved = update_native_document(
        target.services.canvas_document_session_service.snapshot_state()
    )
    assert _attributes(ET.fromstring(saved)) == _attributes(ET.fromstring(ORDINARY))


@pytest.mark.parametrize(
    "field,index", [("node_attributes", "2"), ("edge_attributes", "9")]
)
def test_nested_descriptors_require_local_chemical_targets(views, field, index):
    source, _ = views
    _open(source, NESTED)
    payload = _copy(source)
    attrs = payload["native_structure"]["definitions"]["1"][field]
    attrs[index] = attrs.pop("0")
    assert not validate_clipboard_selection_payload(payload)


@pytest.mark.parametrize("counts", [(1, 0), (0, 1)])
def test_ring_hydrogens_survive_translation_save_and_recopy(views, tmp_path, counts):
    source, target = views
    raw = f"""<CDXML BondLength="20"><page id="1" Width="400" Height="300">
    <fragment id="2">
    <n id="10" p="100 100" Element="7" NumHydrogens="{counts[0]}" AS="N" CIP="N"/>
    <n id="11" p="120 100"/>
    <n id="12" p="126 119" Element="7" NumHydrogens="{counts[1]}"/>
    <n id="13" p="110 131"/>
    <n id="14" p="94 119"/>
    <n id="15" p="110 151"/>
    <b id="20" B="10" E="11" Order="1.5" BS="N" CIP="N"/>
    <b id="21" B="11" E="12" Order="1.5"/>
    <b id="22" B="12" E="13" Order="1.5"/>
    <b id="23" B="13" E="14" Order="1.5"/>
    <b id="24" B="14" E="10" Order="1.5"/>
    <b id="25" B="13" E="15"/>
    </fragment></page></CDXML>""".encode()
    session = _open(source, raw)
    assert source.services.scene_transform_controller.translate_selected_items(
        8.1, -4.3
    )
    payload = _copy(source)
    assert _paste(target, payload)
    path = tmp_path / "ring.cdxml"
    session.save_to_file(str(path))
    saved = ET.fromstring(path.read_bytes())
    assert saved.find(".//n").get("p") != "100 100"
    assert _attributes(saved) == _attributes(ET.fromstring(raw))
    assert (
        tuple(
            int(n.attrib["NumHydrogens"]) for n in saved.findall(".//n[@Element='7']")
        )
        == counts
    )
    again = _copy(target)
    assert again["native_structure"] == payload["native_structure"]
    assert len(again["native_structure"]["orders"]) == 5
    assert again["native_structure"]["bond_attributes"]["0:1"]["BS"] == "N"

    state = target.services.canvas_document_session_service.snapshot_state()
    state["model"]["atoms"][5]["element"] = "F"
    target.services.canvas_document_session_service.apply_state(state)
    data = _copy(target)["native_structure"]
    assert data["atom_attributes"] == {
        "0": {"NumHydrogens": counts[0]},
        "2": {"NumHydrogens": counts[1]},
    }
    assert not _bond_descriptors(data)
    edited = ET.fromstring(update_native_document(state))
    assert (
        tuple(
            int(n.attrib["NumHydrogens"]) for n in edited.findall(".//n[@Element='7']")
        )
        == counts
    )


def _assert_coordination(saved):
    bonds = {bond.attrib["id"]: bond for bond in saved.iter("b")}
    nodes = {node.attrib["id"]: node for node in saved.iter("n")}
    center = saved.find(".//n[@AS='R']")
    assert center.get("Geometry") == "Tetrahedral"
    n, zero, shared, o = center.attrib["BondOrdering"].split()
    assert zero == "0"

    def neighbor(node, ref):
        ends = {bonds[ref].attrib["B"], bonds[ref].attrib["E"]}
        ends.remove(node.attrib["id"])
        return nodes[ends.pop()]

    assert neighbor(center, n).get("Element") == "7"
    assert neighbor(center, o).get("Element") == "8"
    adjacent = neighbor(center, shared)
    assert adjacent.get("Geometry") == "Tetrahedral"
    first, second, *rest = adjacent.attrib["BondOrdering"].split()
    assert first == shared and rest == ["0", "0"]
    assert neighbor(adjacent, second) is not center


def test_pasted_charge_preserves_coordination_until_removed(views):
    source, target = views
    raw = NATIVE.replace(
        b'BondOrdering="20 21 22 0"/>',
        b'BondOrdering="22 0 21 20" Element="7" Charge="1"><t><s>N</s></t></n>',
    )
    _open(source, raw)
    assert _paste(target, _copy(source))
    state = target.services.canvas_document_session_service.snapshot_state()
    saved = ET.fromstring(update_native_document(state))
    _assert_coordination(saved)
    center = saved.find(".//n[@AS='R']")
    assert center.get("Charge") == "1"

    state["marks"].clear()
    state["cdxml_source"]["items"]["marks"].clear()
    state["model"].pop("atom_annotations", None)
    edited = ET.fromstring(update_native_document(state))
    node = edited.find(f".//n[@id='{center.attrib['id']}']")
    assert node is not None
    assert {"Charge", "Geometry", "BondOrdering", "AS"}.isdisjoint(node.attrib)


def test_coordination_rebinds_bonds_on_paste_and_recopy(views):
    source, target = views
    _open(source, NATIVE.replace(b"20 21 22 0", b"22 0 21 20"))
    payload = _copy(source)
    for _ in range(2):
        assert _paste(target, payload)
        state = target.services.canvas_document_session_service.snapshot_state()
        saved = ET.fromstring(update_native_document(state))
        _assert_coordination(saved)
        payload = _copy(target)
        target.services.history_service.undo()


@pytest.mark.parametrize(
    "record",
    [
        {},
        {"Geometry": "<xml>"},
        {"Geometry": []},
        {"ConnectionOrder": [0]},
        {"BondOrdering": "20 21 22 0"},
        {"BondOrdering": ["0:1", "0:2", "0:3", False]},
        {"BondOrdering": ["0:1", "0:2", "0:3", "0:1"]},
        {"BondOrdering": ["0:1", "0:2", "2:4", 0]},
        {"BondOrdering": ["0:1", "0:2", 0, 0]},
        {"BondOrdering": ["0:1", "0:2", "0:3"] + [0] * 14},
    ],
)
def test_invalid_coordination_is_refused(views, record):
    source, _ = views
    _open(source, NATIVE)
    payload = _copy(source)
    assert validate_clipboard_selection_payload(payload)
    payload["native_structure"]["coordination"]["0"] = record
    assert not validate_clipboard_selection_payload(payload)

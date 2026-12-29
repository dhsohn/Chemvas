"""Save and deletion preflight share one native reference policy.

Reaction atom maps and bracket members naming a deleted object refuse the edit
before anything changes, and refuse the save on their own. Ordering that an
earlier edit made obsolete does not block a later deletion.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.features.cdxml_reference_policy import (
    ATOM_MAP_KEYS,
    REFERENCE_KEYS,
    STRUCTURE_REFERENCE_KEYS,
)
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.scene import scene_delete_native_policy as policy
from chemvas.ui.scene.scene_clipboard_controller import SceneClipboardController
from tests.test_cdxml_stereo_descriptors import NATIVE
from tests.test_native_bond_clipboard import RAW
from tests.test_native_deletion_preflight import (
    _WARNING,
    UNGROUPED_OME,
    _depth,
    _erase_atom,
    _native_atom,
    _native_bond,
    _open,
    _press_delete,
    _save,
    _select,
    _watch,
    canvas,  # noqa: F401
)


def test_deletion_prunes_removed_and_replaced_subtrees_in_document_order():
    root = ET.fromstring(
        '<CDXML><page><group id="1"><n id="2"/></group>'
        '<n id="3"><fragment><n id="4"/></fragment><t/></n>'
        '<group><b id="5"/></group></page></CDXML>'
    )
    page = root[0]
    node = page[1]
    assert list(policy._surviving_elements(root, {"1"}, {node[0]})) == [
        root,
        page,
        node,
        node[1],
        page[2],
        page[2][0],
    ]


def _with_page(raw: bytes, extra: str) -> bytes:
    changed = raw.replace(b"</page>", extra.encode() + b"</page>")
    assert changed != raw
    return changed


def _atom_map(key: str, value: str = "11 31") -> bytes:
    return _with_page(
        NATIVE, f'<scheme id="40"><step id="41" {key}="{value}"/></scheme>'
    )


def _bracket(members: str) -> bytes:
    return _with_page(
        NATIVE, f'<bracketedgroup id="40" BracketedObjectIDs="{members}"/>'
    )


CROSSING_BRACKET = _with_page(
    NATIVE,
    '<bracketedgroup id="40" BracketedObjectIDs="14">'
    '<bracketattachment id="41"><crossingbond id="42" BondID="20" InnerAtomID="11"/>'
    "</bracketattachment></bracketedgroup>",
)


def _remove_from_state(state, native_atom: str) -> None:
    atom_id = next(
        int(key)
        for key, value in state["cdxml_source"]["atoms"].items()
        if value == native_atom
    )
    state["model"]["bonds"] = [
        bond
        for bond in state["model"]["bonds"]
        if atom_id not in (bond["a"], bond["b"])
    ]
    del state["model"]["atoms"][atom_id]


def test_preflight_keys_are_a_subset_of_what_save_validates() -> None:
    assert set(STRUCTURE_REFERENCE_KEYS) <= set(REFERENCE_KEYS)
    assert set(ATOM_MAP_KEYS) | {"BracketedObjectIDs"} <= set(STRUCTURE_REFERENCE_KEYS)
    assert len(REFERENCE_KEYS) == len(set(REFERENCE_KEYS))


@pytest.mark.parametrize(
    ("raw", "label"),
    [
        *((_atom_map(key), f"step.{key}") for key in ATOM_MAP_KEYS),
        (_bracket("11 14"), "bracketedgroup.BracketedObjectIDs"),
        (_bracket("20"), "bracketedgroup.BracketedObjectIDs"),
        (CROSSING_BRACKET, "crossingbond.BondID"),
    ],
)
def test_save_independently_rejects_a_removed_reference(raw, label) -> None:
    state = parse_cdxml_document(raw).state
    update_native_document(state)
    _remove_from_state(state, "11")
    with pytest.raises(ValueError, match=label.replace(".", r"\.") + " references"):
        update_native_document(state)


def _erase_bond(view, bond_id: int) -> None:
    bond = view.model.bonds[bond_id]
    a, b = view.model.atoms[bond.a], view.model.atoms[bond.b]
    center = QPointF((a.x + b.x) / 2, (a.y + b.y) / 2)
    view.services.selection.clear()
    set_zoom_for(view, 8)
    view.centerOn(center)
    QApplication.processEvents()
    # Cocoa may draw a hover indicator above the centred target.
    view.services.hover.clear_hover_highlight()
    pos = view.mapFromScene(center)
    owner = view.itemAt(pos)
    while owner is not None and owner.data(0) != "bond":
        owner = owner.parentItem()
    assert owner is not None and owner.data(1) == bond_id
    view.services.tool_mode_controller.set_tool("delete")
    QTest.mouseClick(
        view.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        pos,
    )
    QApplication.processEvents()


def _assert_refused(view, route: str, target: int, label: str) -> None:
    service = view.services.canvas_document_session_service
    before = service.snapshot_state()
    depth = _depth(view)
    messages = _watch(view)
    bond = route.endswith("bond")
    if route.startswith(("cut", "delete")):
        _select(view, bonds={target}) if bond else _select(view, {target})
    board = Mock()
    with (
        patch.object(SceneClipboardController, "_clipboard", lambda _self: board),
        patch(_WARNING) as warning,
    ):
        if route.startswith("cut"):
            QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.Cut))
        elif route.startswith("delete"):
            _press_delete(view)
        elif route == "atom":
            assert view.services.scene_delete_controller.delete_atom(target) is None
        elif route == "bond":
            assert view.services.scene_delete_controller.delete_bond(target) is None
        elif route == "eraser":
            _erase_atom(view, target)
        else:
            _erase_bond(view, target)
        QApplication.processEvents()
    assert service.snapshot_state() == before
    assert _depth(view) == depth
    board.setMimeData.assert_not_called()
    if route.startswith("cut"):
        warning.assert_called_once()
        assert label in warning.call_args.args[2]
    else:
        assert messages and label in messages[-1]


@pytest.mark.parametrize("route", ["cut", "delete", "atom", "eraser"])
@pytest.mark.parametrize(
    ("raw", "label"),
    [
        *((_atom_map(key), f"step.{key}") for key in ATOM_MAP_KEYS),
        (_bracket("11 14"), "bracketedgroup.BracketedObjectIDs"),
    ],
)
def test_atom_deletion_is_refused_intact(canvas, tmp_path, raw, label, route):  # noqa: F811
    session = _open(canvas, raw)
    _assert_refused(canvas, route, _native_atom(canvas, "11"), label)
    _save(session, tmp_path, "kept.cdxml")


@pytest.mark.parametrize("route", ["cut_bond", "delete_bond", "bond", "eraser_bond"])
@pytest.mark.parametrize(
    ("raw", "native_bond", "label"),
    [
        (_bracket("20"), "20", "bracketedgroup.BracketedObjectIDs"),
        # Removing the only bond also removes both bare carbon atoms.
        *((_atom_map(key, "31 14"), "32", f"step.{key}") for key in ATOM_MAP_KEYS),
    ],
)
def test_bond_deletion_is_refused_intact(
    canvas,  # noqa: F811
    tmp_path,
    raw,
    native_bond,
    label,
    route,
):
    session = _open(canvas, raw)
    _assert_refused(canvas, route, _native_bond(canvas, native_bond), label)
    _save(session, tmp_path, "kept.cdxml")


@pytest.mark.parametrize(
    "raw",
    [*(_atom_map(key, "10 30") for key in ATOM_MAP_KEYS), _bracket("10 14 24")],
)
def test_unrelated_references_allow_deletion_and_undo(canvas, tmp_path, raw):  # noqa: F811
    session = _open(canvas, raw)
    target = _native_atom(canvas, "11")
    before = session.snapshot_state()
    assert canvas.services.scene_delete_controller.delete_atom(target) is not None
    assert target not in canvas.model.atoms
    _save(session, tmp_path, "deleted.cdxml")
    canvas.services.history_service.undo()
    assert session.snapshot_state() == before


@pytest.mark.parametrize(
    "owner",
    [
        # Each owner lies inside the deleted contracted atom.
        '<scheme id="40"><step id="41" ReactionStepAtomMap="7 8"/></scheme>',
        '<bracketedgroup id="40" BracketedObjectIDs="7 8"/>',
    ],
)
def test_removed_owner_does_not_block_whole_deletion(canvas, tmp_path, owner):  # noqa: F811
    raw = UNGROUPED_OME.replace(
        b'<fragment id="6" ConnectionOrder="9">',
        b'<fragment id="6" ConnectionOrder="9">' + owner.encode(),
    )
    session = _open(canvas, raw)
    before = session.snapshot_state()
    target = _native_atom(canvas, "5")
    assert canvas.services.scene_delete_controller.delete_atom(target) is not None
    root = _save(session, tmp_path, "owner.cdxml")
    assert root.find('.//*[@id="40"]') is None
    canvas.services.history_service.undo()
    assert session.snapshot_state() == before


def _retype_contracted_atom(view) -> int:
    contracted = _native_atom(view, "5")
    view.services.atom_label_service.add_or_update_atom_label(contracted, "N")
    assert view.model.atoms[contracted].element == "N"
    return _native_atom(view, "4")


@pytest.mark.parametrize("route", ["delete", "atom", "eraser"])
@pytest.mark.parametrize("descendant_owner", [False, True])
def test_retype_makes_old_ordering_obsolete(
    canvas,  # noqa: F811
    tmp_path,
    route,
    descendant_owner,
):
    raw = UNGROUPED_OME
    if descendant_owner:
        # An owner inside the discarded definition goes with the retype.
        raw = raw.replace(
            b'<fragment id="6" ConnectionOrder="9">',
            b'<fragment id="6" ConnectionOrder="9">'
            b'<bracketedgroup id="40" BracketedObjectIDs="4"/>',
        )
    session = _open(canvas, raw)
    target = _retype_contracted_atom(canvas)
    before = session.snapshot_state()
    messages = _watch(canvas)
    if route == "delete":
        _select(canvas, {target})
        _press_delete(canvas)
    elif route == "atom":
        canvas.services.scene_delete_controller.delete_atom(target)
    else:
        _erase_atom(canvas, target)
    assert not messages
    assert target not in canvas.model.atoms
    root = _save(session, tmp_path, "retyped.cdxml")
    assert root.find(".//n[@BondOrdering]") is None
    assert root.find('.//n[@id="4"]') is None
    canvas.services.history_service.undo()
    assert session.snapshot_state() == before


@pytest.mark.parametrize(
    ("extra", "label"),
    [
        (
            '<bracketedgroup id="40" BracketedObjectIDs="4"/>',
            "bracketedgroup.BracketedObjectIDs",
        ),
        (
            (
                '<fragment id="41"><n id="42" p="0 0" NodeType="GenericNickname" '
                'GenericNickname="R" BondOrdering="4"><t><s>R</s></t></n></fragment>'
            ),
            "n.BondOrdering",
        ),
    ],
)
def test_retype_keeps_unrelated_live_references(canvas, extra, label):  # noqa: F811
    _open(canvas, _with_page(UNGROUPED_OME, extra))
    target = _retype_contracted_atom(canvas)
    _assert_refused(canvas, "atom", target, label)


def test_earlier_bond_deletion_makes_elemental_ordering_obsolete(
    canvas,  # noqa: F811
    tmp_path,
):
    # Atom 12 also names bond 20, which it is not an endpoint of.
    raw = NATIVE.replace(b'BondOrdering="21 23 0 0"', b'BondOrdering="20 21 23 0"')
    session = _open(canvas, raw)
    controller = canvas.services.scene_delete_controller
    foreign = _native_bond(canvas, "20")
    _assert_refused(canvas, "bond", foreign, "n.BondOrdering")
    assert controller.delete_bond(_native_bond(canvas, "21")) is not None
    assert controller.delete_bond(_native_bond(canvas, "20")) is not None
    _save(session, tmp_path, "both.cdxml")


@pytest.mark.parametrize(
    ("order", "style", "stale"),
    [(2, "double", True), (1, "wedge", True), (1, "single", False)],
)
def test_rewritten_bond_makes_circular_ordering_obsolete(
    canvas,  # noqa: F811
    tmp_path,
    order,
    style,
    stale,
):
    session = _open(canvas, RAW)
    state = session.snapshot_state()
    owner = state["model"]["bonds"][_native_bond(canvas, "21")]
    owner["order"], owner["style"] = order, style
    session.apply_state(state)
    canvas.services.selection.clear()
    referenced = _native_bond(canvas, "20")
    if not stale:
        _assert_refused(canvas, "bond", referenced, "b.BondCircularOrdering")
        return
    assert canvas.services.scene_delete_controller.delete_bond(referenced) is not None
    root = _save(session, tmp_path, "rewritten.cdxml")
    assert root.find(".//b[@BondCircularOrdering]") is None

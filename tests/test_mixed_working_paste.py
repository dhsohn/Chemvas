"""Pasting native chemistry keeps the destination working drawing editable."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest
from PyQt6.QtCore import QPointF

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.features.cdxml_document import parse_cdxml_document
from tests.canvas_factory import build_canvas_view
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_structure_clipboard import _open, _paste


@pytest.fixture
def views(qt_application):
    pair = build_canvas_view(), build_canvas_view()
    yield pair
    for view in pair:
        view.close()
        view.deleteLater()
    qt_application.processEvents()


def _prepare_working_drawing(views, label):
    source, target = views
    raw = _carbon_bond("O", "8", "1")
    _open(source, raw)
    payload = _copy(source)
    session = target.services.canvas_document_session_service
    working = parse_cdxml_document(raw).state
    del working["cdxml_source"]
    for atom in working["model"]["atoms"].values():
        atom["x"] += 130
        if atom["element"] == "O":
            atom["element"] = label
    session.apply_state(working)
    return target, session, payload


@pytest.mark.parametrize("label", ["Me", "Et", "NH3"])
def test_native_paste_into_working_drawing(views, tmp_path, label):
    target, session, payload = _prepare_working_drawing(views, label)
    before = session.snapshot_state()
    assert _paste(target, payload)
    first = session.snapshot_state()
    history = target.services.history_service
    history.undo()
    assert session.snapshot_state() == before
    history.redo()
    assert session.snapshot_state() == first

    for count in (1, 2):
        path = tmp_path / f"mixed-{count}.cdxml"
        assert not session.save_to_file(str(path))
        saved = path.read_bytes()
        root = ET.fromstring(saved)
        assert len(root.findall('.//n[@Element="8"][@NumHydrogens="1"]')) == count
        assert root.find(".//embeddedobject") is not None or any(
            label == "".join(text.itertext()) for text in root.iter("t")
        )
        ids = {node.attrib["id"] for node in root.iter("n")}
        assert all(b.get("B") in ids and b.get("E") in ids for b in root.iter("b"))
        reopened = parse_cdxml_document(saved)
        assert reopened.has_snapshot
        model = reopened.state["model"]
        assert len(model["bonds"]) == count + 1
        assert label in {a["element"] for a in model["atoms"].values()}
        if count == 1:
            for atom in model["atoms"].values():
                atom["y"] += 100
            session.apply_state(reopened.state)
            assert _paste(target, payload)
            history.undo()
            assert len(target.model.atoms) == 4
            history.redo()


@pytest.mark.parametrize("existing", [False, True])
def test_native_coordinates_follow_current_sheet(views, tmp_path, existing):
    from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for

    source, target = views
    raw = _carbon_bond("O", "8", "1")
    _open(source, raw)
    session = target.services.canvas_document_session_service
    if existing:
        working = parse_cdxml_document(raw).state
        del working["cdxml_source"]
        for atom in working["model"]["atoms"].values():
            atom["x"] += 130
            if atom["element"] == "O":
                atom["element"] = "Me"
        session.apply_state(working)
    assert _paste(target, _copy(source))
    state = session.snapshot_state()
    settings = state["settings"]
    settings["sheet_orientation"] = (
        "portrait" if settings["sheet_orientation"] == "landscape" else "landscape"
    )
    session.apply_state(state)
    path = tmp_path / "resized.cdxml"
    session.save_to_file(str(path))
    page = ET.parse(path).find("page")
    rect = sheet_rect_for(target)
    assert list(map(float, page.get("BoundingBox").split())) == pytest.approx(
        [0, 0, rect.width(), rect.height()]
    )
    atom = next(a for a in target.model.atoms.values() if a.element == "O")
    node = page.find('.//n[@Element="8"]')
    assert list(map(float, node.get("p").split())) == pytest.approx(
        [atom.x - rect.x(), atom.y - rect.y()]
    )


@pytest.mark.parametrize("label", ["Me", "Et", "NH3", "C", "OH"])
def test_connect_working_carbon_to_pasted_carbon(views, tmp_path, label):
    target, session, payload = _prepare_working_drawing(views, label)
    before = session.snapshot_state()
    working_ids = set(target.model.atoms)
    assert _paste(target, payload)
    pasted = session.snapshot_state()
    errors = []
    target.runtime_state.callback_state.error = errors.append

    def carbon_point(ids):
        atom = next(
            a for i, a in target.model.atoms.items() if i in ids and a.element == "C"
        )
        return QPointF(atom.x, atom.y)

    result = target.services.structure_build_service.add_bond_between_points(
        carbon_point(working_ids),
        carbon_point(set(target.model.atoms) - working_ids),
        "single",
        1,
    )
    connected = label in {"C", "OH"}
    if connected:
        assert result is not None
        assert not errors
    else:
        assert result is None
        assert len(errors) == 1 and "CDXML" in errors[0] and label in errors[0]
        assert session.snapshot_state() == pasted

    after = session.snapshot_state()
    path = tmp_path / "connection.cdxml"
    assert not session.save_to_file(str(path))
    saved = path.read_bytes()
    model = parse_cdxml_document(saved).state["model"]
    assert len(model["bonds"]) == (3 if connected else 2)
    assert label in {atom["element"] for atom in model["atoms"].values()}
    oxygens = ET.fromstring(saved).findall('.//n[@Element="8"][@NumHydrogens="1"]')
    assert len(oxygens) == (2 if label == "OH" else 1)

    # A refused connection leaves paste as the most recent undoable edit.
    history = target.services.history_service
    history.undo()
    assert session.snapshot_state() == (pasted if connected else before)
    history.redo()
    assert session.snapshot_state() == after


@pytest.mark.parametrize("label", ["C", "Me", "Et", "NH3"])
def test_recopy_mixed_components_to_blank(views, tmp_path, label):
    target, session, native = _prepare_working_drawing(views, label)
    assert "native_atoms" not in native["native_structure"]
    assert _paste(target, native)
    mixed = _copy(target)
    expected = set(map(int, session.snapshot_state()["cdxml_source"]["atoms"]))
    assert set(mixed["native_structure"]["native_atoms"]) == expected

    blank = build_canvas_view()
    try:
        destination = blank.services.canvas_document_session_service
        before = destination.snapshot_state()
        assert _paste(blank, mixed)
        after = destination.snapshot_state()
        history = blank.services.history_service
        history.undo()
        assert destination.snapshot_state() == before
        history.redo()
        assert destination.snapshot_state() == after
        bound = set(map(int, after["cdxml_source"]["atoms"]))
        assert len(bound) == 2
        assert len(after["cdxml_source"]["bonds"]) == 1
        assert {blank.model.atoms[i].element for i in bound} == {"C", "O"}
        working = set(blank.model.atoms) - bound
        assert len(working) == 2
        if label == "C":
            blank.services.atom_label_service.add_or_update_atom_label(
                min(working), "Me", allow_merge=False
            )
            label = "Me"
        path = tmp_path / "recopied.cdxml"
        assert not destination.save_to_file(str(path))
        raw = path.read_bytes()
        assert (
            len(ET.fromstring(raw).findall('.//n[@Element="8"][@NumHydrogens="1"]'))
            == 1
        )
        destination.apply_state(parse_cdxml_document(raw).state)
        assert label in {blank.model.atoms[i].element for i in working}
        assert set(_copy(blank)["native_structure"]["native_atoms"]) == bound
    finally:
        blank.close()
        blank.deleteLater()


def test_native_scope_requires_complete_components_and_owned_attributes(views):
    target, _, native = _prepare_working_drawing(views, "C")
    assert _paste(target, native)
    mixed = _copy(target)
    data = mixed["native_structure"]
    a, b = data["native_atoms"]
    x, y = sorted({atom["id"] for atom in mixed["atoms"]} - {a, b})
    for invalid in ([], [a], [a, b, b], [a, b, -1], [a, b, False], [x, y]):
        data["native_atoms"] = invalid
        assert not validate_clipboard_selection_payload(mixed)
    data["native_atoms"] = [a, b]
    assert validate_clipboard_selection_payload(mixed)
    data["bond_attributes"] = {f"{x}:{y}": {"BS": "N"}}
    assert not validate_clipboard_selection_payload(mixed)


def test_mixed_paste_into_import_saves_both_components(views, tmp_path):
    target, _, native = _prepare_working_drawing(views, "C")
    assert _paste(target, native)
    imported = views[0]
    assert _paste(imported, _copy(target))
    path = tmp_path / "import.cdxml"
    assert not imported.services.canvas_document_session_service.save_to_file(str(path))
    root = ET.parse(path)
    assert len(root.findall(".//b")) == 3
    assert len(root.findall('.//n[@Element="8"][@NumHydrogens="1"]')) == 2


def _connected_mixed_drawing(views, label):
    """Working C-<label> bridged carbon-to-carbon to a pasted native C-OH."""
    target, session, payload = _prepare_working_drawing(views, label)
    working_ids = set(target.model.atoms)
    assert _paste(target, payload)
    pasted_ids = set(target.model.atoms) - working_ids

    def carbon(ids):
        return next(i for i in sorted(ids) if target.model.atoms[i].element == "C")

    def point(atom_id):
        atom = target.model.atoms[atom_id]
        return QPointF(atom.x, atom.y)

    errors = []
    target.runtime_state.callback_state.error = errors.append
    assert target.services.structure_build_service.add_bond_between_points(
        point(carbon(working_ids)), point(carbon(pasted_ids)), "single", 1
    )
    assert not errors
    terminal = next(i for i in sorted(working_ids) if i != carbon(working_ids))
    return target, session, errors, terminal, carbon(pasted_ids), pasted_ids


def _assert_refused(target, session, errors, before, tmp_path, subject):
    assert len(errors) == 1
    assert errors[0].startswith(f"Cannot save this {subject} in CDXML:")
    assert session.snapshot_state() == before
    path = tmp_path / "refused.cdxml"
    assert not session.save_to_file(str(path))
    assert parse_cdxml_document(path.read_bytes()).has_snapshot
    # The refused edit left no history entry: Undo removes the connection.
    history = target.services.history_service
    history.undo()
    assert sum(bond is not None for bond in target.model.bonds) == 2
    history.redo()
    assert session.snapshot_state() == before


@pytest.mark.parametrize("new_label", ["Me", "Et", "NH3"])
@pytest.mark.parametrize("which", ["working", "pasted"])
def test_unsavable_relabel_of_connected_atom_is_refused(
    views, tmp_path, which, new_label
):
    target, session, errors, terminal, pasted, _ = _connected_mixed_drawing(views, "C")
    atom_id = terminal if which == "working" else pasted
    before = session.snapshot_state()
    target.services.atom_label_service.add_or_update_atom_label(
        atom_id, new_label, show_carbon=True
    )
    assert new_label in errors[0]
    _assert_refused(target, session, errors, before, tmp_path, "label")


@pytest.mark.parametrize("new_label", ["Me", "NH3"])
def test_unsavable_relabel_of_unconnected_pasted_atom_is_refused(views, new_label):
    target, session, payload = _prepare_working_drawing(views, "C")
    working_ids = set(target.model.atoms)
    assert _paste(target, payload)
    pasted = session.snapshot_state()
    errors = []
    target.runtime_state.callback_state.error = errors.append
    atom_id = next(
        i
        for i, atom in target.model.atoms.items()
        if i not in working_ids and atom.element == "C"
    )
    target.services.atom_label_service.add_or_update_atom_label(
        atom_id, new_label, show_carbon=True
    )
    assert len(errors) == 1 and "CDXML" in errors[0] and new_label in errors[0]
    assert session.snapshot_state() == pasted
    target.services.history_service.undo()
    assert len(target.model.atoms) == len(working_ids)


@pytest.mark.parametrize(
    "connect,which,new_label",
    [
        (False, "working", "Me"),
        (False, "pasted", "Cl"),
        (True, "working", "N"),
        (True, "pasted", "Cl"),
    ],
)
def test_savable_relabel_still_applies(views, tmp_path, connect, which, new_label):
    if connect:
        target, session, errors, terminal, _, pasted_ids = _connected_mixed_drawing(
            views, "C"
        )
    else:
        target, session, payload = _prepare_working_drawing(views, "C")
        working_ids = set(target.model.atoms)
        assert _paste(target, payload)
        pasted_ids = set(target.model.atoms) - working_ids
        errors = []
        target.runtime_state.callback_state.error = errors.append
        terminal = max(working_ids)
    oxygen = next(i for i in pasted_ids if target.model.atoms[i].element == "O")
    atom_id = terminal if which == "working" else oxygen
    before = session.snapshot_state()
    target.services.atom_label_service.add_or_update_atom_label(
        atom_id, new_label, show_carbon=True
    )
    assert not errors
    assert target.model.atoms[atom_id].element == new_label
    edited = session.snapshot_state()
    path = tmp_path / "relabel.cdxml"
    assert not session.save_to_file(str(path))
    atoms = parse_cdxml_document(path.read_bytes()).state["model"]["atoms"]
    assert new_label in {atom["element"] for atom in atoms.values()}
    history = target.services.history_service
    history.undo()
    assert session.snapshot_state() == before
    history.redo()
    assert session.snapshot_state() == edited


@pytest.mark.parametrize("route", ["shortcut", "mark_tool"])
def test_unsavable_charge_on_connected_working_label_is_refused(views, tmp_path, route):
    target, session, errors, terminal, _, _ = _connected_mixed_drawing(views, "OH")
    before = session.snapshot_state()
    marks = target.services.canvas_mark_scene_service
    if route == "shortcut":
        marks.change_charge_for_atom(terminal, 1)
    else:
        atom = target.model.atoms[terminal]
        assert (
            marks.add_mark_for_atom(
                terminal, QPointF(atom.x + 10, atom.y - 10), kind="plus"
            )
            is None
        )
    assert "neutral" in errors[0]
    _assert_refused(
        target,
        session,
        errors,
        before,
        tmp_path,
        "charge" if route == "shortcut" else "mark",
    )


def test_charge_on_unbridged_working_atom_still_applies(views, tmp_path):
    target, session, payload = _prepare_working_drawing(views, "OH")
    working_ids = set(target.model.atoms)
    assert _paste(target, payload)
    errors = []
    target.runtime_state.callback_state.error = errors.append
    terminal = max(working_ids)
    before = session.snapshot_state()
    target.services.canvas_mark_scene_service.change_charge_for_atom(terminal, 1)
    assert not errors
    assert target.model.atom_annotations[terminal] == {"formal_charge": 1}
    edited = session.snapshot_state()
    history = target.services.history_service
    history.undo()
    assert session.snapshot_state() == before
    history.redo()
    assert session.snapshot_state() == edited


@pytest.mark.parametrize("new_label,merged", [("Me", False), ("N", True)])
def test_label_merge_into_pasted_atom_follows_native_support(
    views, tmp_path, new_label, merged
):
    target, session, errors, _, _, pasted_ids = _connected_mixed_drawing(views, "C")
    oxygen = next(i for i in pasted_ids if target.model.atoms[i].element == "O")
    before = session.snapshot_state()
    atom = target.model.atoms[oxygen]
    result = target.services.atom_label_service.add_labelled_atom(
        new_label, atom.x, atom.y
    )
    if not merged:
        assert result is None
        assert new_label in errors[0]
        _assert_refused(target, session, errors, before, tmp_path, "label")
        return
    assert result is not None
    assert not errors
    assert target.model.atoms[result].element == new_label
    assert len(target.model.atoms) == 4
    path = tmp_path / "merged.cdxml"
    assert not session.save_to_file(str(path))
    target.services.history_service.undo()
    assert session.snapshot_state() == before


@pytest.mark.parametrize("subject", ["label", "charge"])
def test_bridge_edit_checks_overlapping_paint_before_recording(
    views, tmp_path, subject
):
    target, session, errors, _, carbon, _ = _connected_mixed_drawing(views, "C")
    before = session.snapshot_state()
    if subject == "label":
        target.services.atom_label_service.add_or_update_atom_label(
            carbon, "N", show_carbon=True
        )
    else:
        target.services.canvas_mark_scene_service.change_charge_for_atom(carbon, 1)
    if errors:
        assert "paint order" in errors[0]
        _assert_refused(target, session, errors, before, tmp_path, subject)
    else:
        # Font metrics can leave these objects disjoint on other platforms.
        assert session.snapshot_state() != before
        session.save_to_file(str(tmp_path / "disjoint.cdxml"))

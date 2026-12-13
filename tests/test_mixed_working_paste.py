"""Pasting native chemistry keeps the destination working drawing editable."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest
from PyQt6.QtCore import QPointF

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

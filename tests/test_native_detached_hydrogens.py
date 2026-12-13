"""A detached OH or NH2 retains its written count on save and copy."""

import pytest

from tests.test_native_atom_identity_transfer import _blocked_cut, _native_label
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste


@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
@pytest.mark.parametrize("explicit", [False, True])
def test_detached_label_copies_before_and_after_reopen(
    views, tmp_path, label, number, count, explicit
):
    source, target = views
    raw = _carbon_bond(label, number, count)
    if not explicit:
        raw = raw.replace(f' NumHydrogens="{count}"'.encode(), b"")
    session = _open(source, raw)
    source.services.selection.restore_ids({0}, set())
    assert source.services.scene_delete_controller.delete_selected_items()
    path = tmp_path / "detached.cdxml"
    for reopened in (False, True):
        if reopened:
            session.save_to_file(str(path))
            _open(source, path.read_bytes())
        payload = _copy(source)
        assert len(payload["atoms"]) == 1 and not payload["bonds"]
        assert _paste(target, payload)
        assert _native_label(session) == (label, number, count)
        assert _native_label(target.services.canvas_document_session_service) == (
            label,
            number,
            count,
        )
        target.services.history_service.undo()


@pytest.mark.parametrize("number,count", [("7", "1"), ("8", "2")])
def test_detachment_cannot_hide_conflicting_identity(views, number, count):
    source, _ = views
    session = _open(source, _carbon_bond("OH", number, count))
    state = session.snapshot_state()
    del state["model"]["atoms"][0]
    state["model"]["bonds"] = []
    session.apply_state(state)
    source.services.selection.select_all()
    with pytest.raises(ValueError, match="hydrogen label"):
        _native_label(session)
    _blocked_cut(source, session, "hydrogen label")


@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
@pytest.mark.parametrize("explicit", [False, True])
def test_new_live_attachment_cannot_be_cut_away_from_label(
    views, label, number, count, explicit
):
    import xml.etree.ElementTree as ET

    from tests.test_native_structure_growth import _grow

    source, _ = views
    root = ET.fromstring(_carbon_bond(label, number, count))
    fragment = root.find("./page/fragment")
    fragment.remove(fragment.find("b"))
    if not explicit:
        fragment.find("n[@id='4']").attrib.pop("NumHydrogens")
    session = _open(source, ET.tostring(root))
    assert _grow(source, 1, "sprout") is not None
    source.services.selection.restore_ids({1}, set())
    _blocked_cut(source, session, "hydrogen label")
    assert _copy(source)["native_structure"]

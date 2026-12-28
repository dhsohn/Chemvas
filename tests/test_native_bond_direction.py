"""Bond side follows the directed endpoints unless the source requests Auto."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.features.export.cdxml_caption_clearance import require_clear_translation
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste


def _chain(position, reverse=False, connected=True, order="2"):
    side = f'DoublePosition="{position}"' if position else ""
    ends = 'B="4" E="3"' if reverse else 'B="3" E="4"'
    extra = '<b id="8" B="3" E="7"/>' if connected else ""
    return (
        '<CDXML BondSpacing="20"><page id="1" BoundingBox="0 0 400 300">'
        '<fragment id="2"><n id="3" p="100 100"/><n id="4" p="200 100"/>'
        f'<n id="7" p="100 60"/><b id="5" {ends} Order="{order}" {side}/>'
        f"{extra}</fragment></page></CDXML>"
    ).encode()


def _offsets(view):
    graphics = view.runtime_state.bond_graphics_state
    bond_id = next(
        i for i, b in enumerate(view.model.bonds) if b is not None and b.order == 2
    )
    bond = view.model.bonds[bond_id]
    origin = view.model.atoms[bond.a].y
    return sorted(
        i.sceneBoundingRect().center().y() - origin
        for i in graphics.bond_items[bond_id]
    )


@pytest.mark.parametrize("order", ["1.5", "2"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("side", ["Left", "Right", "Center", "Auto", None])
def test_canvas_and_clearance_agree_with_an_upper_neighbor(views, order, reverse, side):
    raw = _chain(side, reverse, order=order)
    source, target = views
    _open(source, raw)
    sign = 1 if side == "Left" else -1
    if reverse and side in ("Left", "Right"):
        sign = -sign
    expected = [-10, 10] if side == "Center" else sorted([0, 20 * sign])
    assert _offsets(source) == pytest.approx(expected)
    root = ET.fromstring(raw)

    def check(y):
        require_clear_translation(root, {0: [(145, 139, 155, 141)]}, {0: [0, y - 40]})

    for y in expected:
        with pytest.raises(ValueError, match="collision with bond"):
            check(y)
    check(0 if side == "Center" else -20 * sign)
    assert _paste(target, _copy(source))
    assert _offsets(target) == pytest.approx(expected)


def test_unconnected_atom_does_not_influence_automatic_side(views):
    source, _ = views
    _open(source, _chain(None, connected=False))
    assert _offsets(source) == pytest.approx([0, 20])


def test_edited_side_is_directed_after_automatic_import(views, tmp_path):
    source, target = views
    session = _open(source, _chain("Auto"))
    source.services.scene_transform_controller.apply_bond_style(0, "double_outer", 2)
    assert source.model.bonds[0].style == "double_outer"
    expected = _offsets(source)
    assert _paste(target, _copy(source))
    assert _offsets(target) == pytest.approx(expected)
    path = tmp_path / "side.cdxml"
    session.save_to_file(str(path))
    _open(source, ET.tostring(ET.parse(path).getroot()))
    assert _offsets(source) == pytest.approx(expected)


@pytest.mark.parametrize(
    "attrs",
    [
        'Order="1" Display="Dash"',
        'Order="1.5"',
        'Order="2" Display="Dash" DoublePosition="Center"',
    ],
)
def test_dotted_spacing_is_not_reset_on_transfer(views, attrs):
    source, target = views
    raw = (
        '<CDXML HashSpacing="10"><page id="1" BoundingBox="0 0 400 300"><fragment id="2"><n id="3" p="100 100"/><n id="4" p="200 100"/>'
        f'<b id="5" B="3" E="4" {attrs}/></fragment></page></CDXML>'
    ).encode()
    _open(source, raw)

    def dots(view):
        return next(
            i.path().elementCount()
            for i in view.runtime_state.bond_graphics_state.bond_items[0]
            if hasattr(i, "path")
        )

    assert _paste(target, _copy(source))
    assert dots(target) == dots(source) > 0


def _ring():
    return (
        _chain("Auto")
        .replace(b"100 60", b"100 10")
        .replace(
            b"</fragment>",
            b'<n id="9" p="200 140"/><n id="10" p="100 140"/>'
            b'<b id="11" B="4" E="9"/><b id="12" B="9" E="10"/>'
            b'<b id="13" B="10" E="3"/></fragment>',
        )
    )


def test_auto_ring_side_ignores_external_substituent(views):
    source, _ = views
    raw = _ring()
    _open(source, raw)
    assert _offsets(source) == pytest.approx([0, 20])
    with pytest.raises(ValueError, match="collision with bond"):
        require_clear_translation(
            ET.fromstring(raw), {0: [(148, 49, 152, 51)]}, {0: [0, 70]}
        )


@pytest.mark.parametrize("side", ["Auto", "Right"])
def test_inset_end_is_not_a_preexisting_contact(side):
    root = ET.fromstring(_chain(side))
    with pytest.raises(ValueError, match="collision with bond"):
        require_clear_translation(root, {0: [(108, 79, 112, 81)]}, {0: [40, 0]})


def test_added_double_uses_its_written_side(views, tmp_path):
    source, target = views
    session = _open(
        source, _chain(None).replace(b'<b id="5" B="3" E="4" Order="2" />', b"")
    )
    builder = source.services.structure_build_service
    builder.add_bond_between_points(
        builder.atom_point(0), builder.atom_point(1), "double", 2
    )
    expected = _offsets(source)
    assert _paste(target, _copy(source))
    assert _offsets(target) == pytest.approx(expected)
    path = tmp_path / "added.cdxml"
    session.save_to_file(str(path))
    _open(source, ET.tostring(ET.parse(path).getroot()))
    assert _offsets(source) == pytest.approx(expected)


def test_copy_only_new_bond_keeps_native_page_spacing(views):
    from PyQt6.QtCore import QPointF

    source, target = views
    _open(source, _chain(None, order="1"))
    builder = source.services.structure_build_service
    before = set(source.model.atoms)
    origin = builder.atom_point(1) + QPointF(0, 100)
    builder.add_bond_between_points(origin, origin + QPointF(100, 0), "double", 2)
    added = set(source.model.atoms) - before
    assert len(added) == 2
    source.services.selection.restore_ids(added, set())
    payload = (
        source.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    assert _paste(target, payload)
    assert _offsets(target) == pytest.approx(_offsets(source))


def test_reversed_redrawn_ring_bond_keeps_side(views, tmp_path):
    source, target = views
    session = _open(source, _ring())
    source.services.selection.restore_ids(set(), {0})
    assert source.services.scene_delete_controller.delete_selected_items()
    builder = source.services.structure_build_service
    builder.add_bond_between_points(
        builder.atom_point(1), builder.atom_point(0), "double", 2
    )
    expected = _offsets(source)
    redrawn = next(b for b in source.model.bonds if b and b.order == 2)
    assert (redrawn.a, redrawn.b) == (1, 0)
    assert expected == pytest.approx([-20, 0])
    assert _paste(target, _copy(source))
    assert _offsets(target) == pytest.approx(expected)
    path = tmp_path / "redrawn.cdxml"
    session.save_to_file(str(path))
    _open(source, ET.tostring(ET.parse(path).getroot()))
    assert _offsets(source) == pytest.approx(expected)


@pytest.mark.parametrize("position,sign", [("Right", -1), ("Left", 1)])
def test_explicit_ring_side_follows_page_axis(views, position, sign):
    source, _ = views
    _open(
        source,
        _ring()
        .replace(b"Auto", position.encode())
        .replace(b'B="3" E="4"', b'B="4" E="3"'),
    )
    assert _offsets(source) == pytest.approx(sorted([0, -sign * 20]))


@pytest.mark.parametrize(
    "position,label", [("Left", "CDXML Left"), ("Auto", "Automatic")]
)
def test_native_menu_reports_stored_direction(
    views, monkeypatch, position, label, tmp_path
):
    from PyQt6.QtCore import QPointF, Qt

    from chemvas.ui.canvas.canvas_view_ports import pointer_controller_for_view
    from tests.test_canvas_view_event_fallthrough import _FakeEvent, _FakeMenu

    source, _ = views
    _open(
        source,
        _ring()
        .replace(b"Auto", position.encode())
        .replace(b'B="3" E="4"', b'B="4" E="3"'),
    )
    controller = pointer_controller_for_view(source)
    monkeypatch.setattr(controller, "_context_bond_id", lambda _: 0)
    event = _FakeEvent(button=Qt.MouseButton.RightButton, global_pos=QPointF(30, 40))
    assert controller._show_double_bond_context_menu(event, menu_factory=_FakeMenu)
    menu = _FakeMenu.instances.pop()
    expected = ["CDXML Left", "Centered", "CDXML Right"]
    if position == "Auto":
        expected.insert(0, label)
    assert [a.label for a in menu.actions] == expected
    assert menu.actions[0].checked
    if position == "Auto":
        menu.actions[1].trigger()
        assert _offsets(source) == pytest.approx([-20, 0])
        assert _paste(views[1], _copy(source))
        assert _offsets(views[1]) == pytest.approx([-20, 0])
        path = tmp_path / "explicit.cdxml"
        source.services.canvas_document_session_service.save_to_file(str(path))
        assert ET.parse(path).find(".//b").get("DoublePosition") == "Left"
        source.services.history_service.undo()
        assert _offsets(source) == pytest.approx([0, 20])
        source.services.history_service.redo()
        assert _offsets(source) == pytest.approx([-20, 0])
        menu.actions[0].trigger()
        assert _offsets(source) == pytest.approx([0, 20])
        source.services.scene_transform_controller.apply_bond_style(0, "double", 2)
        assert _offsets(source) == pytest.approx([-20, 0])
    menu.actions[-1].trigger()
    assert source.model.bonds[0].style == "double_outer"
    assert _offsets(source) == pytest.approx([0, 20])


@pytest.mark.parametrize(
    "spacing,gaps",
    [(b'BondSpacingAbs="10"', (10, 10)), (b'BondSpacing="20"', (20, 30))],
)
def test_preview_uses_native_spacing_during_drag(views, spacing, gaps):
    from PyQt6.QtCore import QPointF

    from chemvas.ui.molecule.bond_preview_access import (
        build_bond_preview_items_for,
        update_bond_preview_items_for,
    )

    source, _ = views
    _open(source, _chain(None, order="1").replace(b'BondSpacing="20"', spacing))
    settings = source.runtime_state.tool_settings_state
    settings.active_bond_style = "double"
    settings.active_bond_order = 2
    before = source.renderer.style
    start = QPointF(50, 180)
    items = build_bond_preview_items_for(source, start, QPointF(150, 180))

    def gap():
        return abs(
            items[1].sceneBoundingRect().center().y()
            - items[0].sceneBoundingRect().center().y()
        )

    assert gap() == pytest.approx(gaps[0])
    assert update_bond_preview_items_for(source, items, start, QPointF(200, 180))
    assert gap() == pytest.approx(gaps[1])
    assert source.renderer.style is before


def test_preview_snapping_to_fragment_uses_its_dimensions(views):
    from PyQt6.QtCore import QPointF

    from chemvas.ui.tools.bond_tool import BondTool

    source, _ = views
    _open(
        source,
        _chain(None, order="1").replace(
            b'<fragment id="2"', b'<fragment id="2" BondSpacingAbs="10"'
        ),
    )
    settings = source.runtime_state.tool_settings_state
    settings.active_bond_style = "double"
    settings.active_bond_order = 2
    tool = BondTool(source)
    end = source.services.structure_build_service.atom_point(1)
    start = end + QPointF(100, 0)
    tool._set_preview_items(start, end)
    tool._set_preview_items(start, end, 1)
    a, b = tool._preview_items
    assert abs(
        a.sceneBoundingRect().center().y() - b.sceneBoundingRect().center().y()
    ) == pytest.approx(10)
    tool._clear_preview_items()


@pytest.mark.parametrize("initial", ["1", "2"])
def test_reverse_overlay_preview_and_release_agree(views, initial):
    from chemvas.ui.molecule.bond_preview_access import build_bond_preview_items_for

    source, _ = views
    _open(source, _chain("Auto" if initial == "2" else None, order=initial))
    settings = source.runtime_state.tool_settings_state
    settings.active_bond_style = "double"
    settings.active_bond_order = 2
    builder = source.services.structure_build_service
    start, end = builder.atom_point(1), builder.atom_point(0)
    if initial == "2":
        source.services.scene_transform_controller.apply_bond_style(0, "double", 2)
        assert _offsets(source) == pytest.approx([0, 20])
    items = build_bond_preview_items_for(source, start, end, 1, 0)
    offsets = sorted(i.sceneBoundingRect().center().y() - start.y() for i in items)
    builder.add_bond_between_points(start, end, "double", 2)
    assert _offsets(source) == pytest.approx([0, 20])
    assert offsets == pytest.approx(_offsets(source))


def test_click_double_over_auto_requests_explicit_left(views):
    from chemvas.ui.tools.bond_tool import BondTool

    source, _ = views
    _open(source, _chain("Auto"))
    settings = source.runtime_state.tool_settings_state
    settings.active_bond_style = "double"
    settings.active_bond_order = 2
    assert BondTool(
        source, context=source.services.tool_controller.context
    )._apply_active_style_to_bond(0)
    assert _offsets(source) == pytest.approx([0, 20])


def test_angle_snap_near_but_outside_commit_radius(views, monkeypatch):
    from types import SimpleNamespace

    from PyQt6.QtCore import QPointF

    from chemvas.ui.tools.bond_tool import BondTool

    source, _ = views
    _open(source, _chain(None, order="1"))
    settings = source.runtime_state.tool_settings_state
    settings.active_bond_style = "double"
    settings.active_bond_order = 2
    builder = source.services.structure_build_service
    start, end = builder.atom_point(1), builder.atom_point(0)
    tool = BondTool(source, context=source.services.tool_controller.context)
    tool._start_pos = start
    tool._press_scene_pos = start
    tool._start_atom_id = 1
    snapped = end + QPointF(source.renderer.style.bond_length_px * 0.18, 0)
    monkeypatch.setattr(tool.context, "scene_pos_from_event", lambda _: snapped)
    monkeypatch.setattr(tool, "_snap_endpoint", lambda *_: snapped)
    event = SimpleNamespace(position=lambda: QPointF(source.mapFromScene(snapped)))
    assert tool.on_mouse_move(event)
    assert tool.angle_guide is not None
    tool._clear_preview_items()

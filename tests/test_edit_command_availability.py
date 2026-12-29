"""Edit-menu commands are enabled only when they have something to act on."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

from chemvas.ui.scene import (
    image_actions,
    scene_group_operations,
    scene_transform_controller,
    stacking_actions,
)
from chemvas.ui.scene.scene_transform_controller import SceneTransformController
from chemvas.ui.window import main_window_ports as ports
from chemvas.ui.window.main_window_ports import (
    EditCommandAvailability,
    edit_command_availability_for_window,
)

if TYPE_CHECKING:
    import pytest


def _canvas(*, transformable: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        services=SimpleNamespace(
            scene_transform_controller=SimpleNamespace(
                has_transformable_selection=lambda: transformable
            ),
        )
    )


def _patch_window(
    monkeypatch: pytest.MonkeyPatch,
    *,
    canvas: SimpleNamespace | None,
    group: bool = False,
    ungroup: bool = False,
    stack: bool = False,
    image: bool = False,
) -> object:
    window = object()
    monkeypatch.setattr(ports, "active_canvas_or_none_for_window", lambda _w: canvas)
    monkeypatch.setattr(
        scene_group_operations, "can_group_selection_for", lambda _c: group
    )
    monkeypatch.setattr(
        scene_group_operations, "can_ungroup_selection_for", lambda _c: ungroup
    )
    monkeypatch.setattr(stacking_actions, "has_stackable_selection", lambda _c: stack)
    monkeypatch.setattr(image_actions, "has_selected_image", lambda _c: image)
    return window


def test_without_canvas_selection_commands_are_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _patch_window(monkeypatch, canvas=None)

    assert edit_command_availability_for_window(window) == EditCommandAvailability()


def test_empty_canvas_selection_disables_selection_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _patch_window(monkeypatch, canvas=_canvas())

    availability = edit_command_availability_for_window(window)

    assert availability == EditCommandAvailability()


def test_canvas_predicates_drive_each_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _patch_window(
        monkeypatch,
        canvas=_canvas(transformable=True),
        group=True,
        ungroup=True,
        stack=True,
        image=True,
    )

    assert edit_command_availability_for_window(window) == EditCommandAvailability(
        group=True,
        ungroup=True,
        transform=True,
        stack=True,
        image_properties=True,
    )


def test_each_canvas_command_follows_only_its_own_predicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _patch_window(monkeypatch, canvas=_canvas(), ungroup=True)
    assert edit_command_availability_for_window(window) == EditCommandAvailability(
        ungroup=True
    )

    window = _patch_window(monkeypatch, canvas=_canvas(), stack=True)
    assert edit_command_availability_for_window(window) == EditCommandAvailability(
        stack=True
    )

    window = _patch_window(monkeypatch, canvas=_canvas(), image=True)
    assert edit_command_availability_for_window(window) == EditCommandAvailability(
        image_properties=True
    )


def test_group_predicate_follows_grouping_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    canvas = SimpleNamespace(
        runtime_state=SimpleNamespace(group_state=SimpleNamespace(groups={})),
        model=SimpleNamespace(bonds=[]),
    )
    monkeypatch.setattr(
        scene_group_operations, "_selected_group_members_for", lambda _c: (set(), [])
    )
    plan: list[object | None] = [None]
    monkeypatch.setattr(scene_group_operations, "grouping_plan", lambda *_args: plan[0])

    assert not scene_group_operations.can_group_selection_for(canvas)
    plan[0] = object()
    assert scene_group_operations.can_group_selection_for(canvas)


def test_group_predicate_stays_enabled_when_grouping_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    canvas = SimpleNamespace(
        runtime_state=SimpleNamespace(group_state=SimpleNamespace(groups={})),
        model=SimpleNamespace(bonds=[]),
    )
    monkeypatch.setattr(
        scene_group_operations, "_selected_group_members_for", lambda _c: (set(), [])
    )

    def refuse(*_args: object) -> None:
        raise ValueError("not connected")

    monkeypatch.setattr(scene_group_operations, "grouping_plan", refuse)

    assert scene_group_operations.can_group_selection_for(canvas)


def test_ungroup_predicate_needs_a_group_among_the_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        scene_group_operations, "_selected_group_members_for", lambda _c: ({1}, [])
    )
    found: list[set[int]] = [set()]
    monkeypatch.setattr(
        scene_group_operations, "group_ids_for_members_for", lambda *_a: found[0]
    )

    assert not scene_group_operations.can_ungroup_selection_for(object())
    found[0] = {7}
    assert scene_group_operations.can_ungroup_selection_for(object())


def _item(selected: bool) -> SimpleNamespace:
    return SimpleNamespace(isSelected=lambda: selected)


def test_stacking_needs_a_selected_image_or_shape() -> None:
    lists = {"image_items": [_item(False)], "shape_items": [_item(False)]}
    canvas = SimpleNamespace(
        runtime_state=SimpleNamespace(scene_items=lists.__getitem__)
    )
    assert not stacking_actions.has_stackable_selection(canvas)

    lists["shape_items"].append(_item(True))
    assert stacking_actions.has_stackable_selection(canvas)
    del lists["shape_items"]
    lists["image_items"].append(_item(True))
    assert stacking_actions.has_stackable_selection(canvas)


def test_image_properties_needs_a_selected_image() -> None:
    lists = {"image_items": [None, _item(False)]}
    canvas = SimpleNamespace(
        runtime_state=SimpleNamespace(scene_items=lists.__getitem__)
    )
    assert not image_actions.has_selected_image(canvas)

    selected = [_item(True), _item(True)]
    lists["image_items"].extend(selected)
    assert image_actions.has_selected_image(canvas)
    assert image_actions.selected_images_for(canvas) == selected


def test_transform_needs_selected_atoms_or_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = SceneTransformController.__new__(SceneTransformController)
    controller.canvas = object()
    atoms: list[set[int]] = [set()]
    items: list[list[object]] = [[]]
    monkeypatch.setattr(
        scene_transform_controller,
        "selected_atom_ids_for_transform_for",
        lambda _c: atoms[0],
    )
    monkeypatch.setattr(
        scene_transform_controller,
        "selected_items_for_transform_for",
        lambda _c: items[0],
    )
    assert not controller.has_transformable_selection()

    items[0] = [object()]
    assert controller.has_transformable_selection()
    items[0] = []
    atoms[0] = {3}
    assert controller.has_transformable_selection()

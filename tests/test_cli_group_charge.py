"""CLI composition clears group-label ink without moving ordinary marks."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from chemvas.bootstrap import document_composition as cli
from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.features.document_composition import compose_document_state
from tests.document_file_helpers import read_document

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("qt_application")


def _composition(element: str, charge: int) -> dict[str, Any]:
    return {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": [
            {
                "id": 0,
                "element": element,
                "explicit_label": True,
                "x": -27.713,
                "y": 16,
                "formal_charge": charge,
            },
            {"id": 1, "element": "C", "x": 0, "y": 0},
        ],
        "bonds": [{"a": 0, "b": 1, "order": 1}],
    }


def _compose(tmp_path: Path, composition: dict[str, Any]) -> dict[str, Any]:
    request = tmp_path / "group.json"
    output = tmp_path / "group.cdxml"
    request.write_text(json.dumps(composition), encoding="utf-8")
    assert cli.run(["compose-document", str(request), "--output", str(output)]) == 0
    return dict(read_document(output).state)


def test_h3n_charge_clears_the_label_along_original_diagonal(tmp_path: Path) -> None:
    composition = _composition("H3N", 1)
    original = compose_document_state(composition)["marks"][0]
    state = _compose(tmp_path, composition)
    (mark,) = state["marks"]
    assert mark["kind"] == "plus"
    # The bond leaves to the upper right, so the charge is on the upper left.
    assert mark["dx"] == pytest.approx(mark["dy"])
    assert mark["dy"] <= original["dy"] < 0
    assert mark["x"] == pytest.approx(-27.713 + mark["dx"])
    assert mark["y"] == pytest.approx(16 + mark["dy"])

    with offscreen_document_scene(state, command="render-document") as context:
        label = context.state.atom_graphics_state.atom_items[0]
        (plus,) = context.state.mark_items()
        ink = label.mapToScene(label.glyph_path())
        charge = plus.mapToScene(plus.glyph_path())
        assert not ink.isEmpty() and not charge.isEmpty()
        assert not ink.intersects(charge)
        box, symbol = ink.boundingRect(), charge.boundingRect()
        gap = max(box.left() - symbol.right(), box.top() - symbol.bottom())
        # Fonts vary by host. A clear mark stays put, a moved one stops at 1 px.
        shift = original["dy"] - mark["dy"]
        assert gap == pytest.approx(max(1.0, gap - shift), abs=1e-5)


@pytest.mark.parametrize(("element", "charge"), [("N", 1), ("H3N", 0)])
def test_ordinary_composition_skips_measurement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, element: str, charge: int
) -> None:
    def unexpected_scene(*args: object, **kwargs: object) -> None:
        pytest.fail("unexpected group-label measurement")

    monkeypatch.setattr(cli, "offscreen_document_scene", unexpected_scene)
    composition = _composition(element, charge)
    expected = compose_document_state(composition)["marks"]
    actual = _compose(tmp_path, composition)["marks"]
    assert [(m["dx"], m["dy"]) for m in actual] == [
        (m["dx"], m["dy"]) for m in expected
    ]

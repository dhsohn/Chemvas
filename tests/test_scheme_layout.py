from __future__ import annotations

from copy import deepcopy
from dataclasses import FrozenInstanceError
from decimal import Decimal
from typing import Any

import pytest

from chemvas.domain.document import CANVAS_FILE_VERSION, build_document_payload
from chemvas.features.document_composition import compose_document_state
from chemvas.features.scheme_layout import (
    merged_layout_groups,
    service,
    validate_layout_request,
    wrap_layout_row,
)

_HASH = "a" * 64


def _align_request() -> dict[str, Any]:
    request = _request()
    request["mode"] = "align-y"
    for block in request["rows"][0]["blocks"]:
        block.pop("anchor_atom", None)
    return request


def test_align_y_explicit_parts_and_references_preserve_native_groups() -> None:
    state, request = _state(), _align_request()
    request["rows"][0]["blocks"][0].update(atoms=[0, 1, 4, 5], parts=[[0, 1], [4, 5]])
    request["rows"][0]["reference_blocks"] = [1]
    state["groups"] = [{"atoms": [0, 1, 4, 5], "items": [["notes", 0]]}]
    original = deepcopy(state)
    result = _validate(state, request)
    assert result.mode == "align-y"
    assert result.rows[0].reference_blocks == (1,)
    assert result.rows[0].blocks[0].parts == ((0, 1), (4, 5))
    assert result.rows[0].blocks[1].parts == ()
    groups = merged_layout_groups(state, result)
    assert groups == state["groups"]
    groups[0]["items"].clear()
    assert state == original


@pytest.mark.parametrize(
    ("parts", "error"),
    [
        ([], "non-empty"),
        ([[]], "non-empty"),
        ([[0]], "every block atom"),
        ([[0, 1], [0]], "duplicate"),
        ([[0, 0, 1]], "duplicate"),
        ([[0, 99]], "belong"),
        ([[True, 1]], "integer indices"),
        ([[0], [1]], "must not cut bonds"),
    ],
)
def test_align_y_rejects_invalid_atom_partitions(parts, error) -> None:
    request = _align_request()
    request["rows"][0]["blocks"][0]["parts"] = parts
    with pytest.raises(ValueError, match=error):
        _validate(_state(), request)


def test_align_y_must_not_cut_dotted_contacts_or_assign_ambiguous_decorations() -> None:
    state, request = _state(), _align_request()
    state["model"]["bonds"][0]["style"] = "dotted"
    request["rows"][0]["blocks"][0]["parts"] = [[0], [1]]
    with pytest.raises(ValueError, match="must not cut bonds"):
        _validate(state, request)
    request = _align_request()
    request["rows"][0]["blocks"][1].update(atoms=[2, 3, 4, 5], parts=[[2, 3], [4, 5]])
    with pytest.raises(ValueError, match="cannot move brackets"):
        _validate(_state(), request)


@pytest.mark.parametrize("references", [[], [0, 0], [2], [-1], [True], [0.0], None])
def test_align_y_rejects_invalid_reference_blocks(references) -> None:
    request = _align_request()
    request["rows"][0]["reference_blocks"] = references
    with pytest.raises(ValueError):
        _validate(_state(), request)


@pytest.mark.parametrize(
    "field", ["gap", "row_gap", "caption_gap", "line_gap", "max_row_width"]
)
def test_align_y_rejects_inapplicable_reflow_options(field) -> None:
    request = _align_request()
    request[field] = 20
    with pytest.raises(ValueError, match="omit gaps"):
        _validate(_state(), request)


def test_align_y_rejects_atom_anchor_and_arrange_rejects_alignment_fields() -> None:
    request = _align_request()
    request["rows"][0]["blocks"][0]["anchor_atom"] = 0
    with pytest.raises(ValueError, match="omit anchor_atom"):
        _validate(_state(), request)
    request = _request()
    request["rows"][0]["blocks"][0]["parts"] = [[0, 1]]
    with pytest.raises(ValueError, match="parts requires"):
        _validate(_state(), request)
    request = _request()
    request["rows"][0]["reference_blocks"] = [0]
    with pytest.raises(ValueError, match="reference_blocks requires"):
        _validate(_state(), request)


@pytest.mark.parametrize("mode", [None, False, [], {}, "automatic", "align-x"])
def test_unknown_alignment_modes_fail_closed(mode) -> None:
    request = _request()
    request["mode"] = mode
    with pytest.raises(ValueError, match="layout mode"):
        _validate(_state(), request)


def _state() -> dict[str, Any]:
    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": index, "element": "C", "x": index * 20, "y": 0}
                for index in range(6)
            ],
            "bonds": [{"a": first, "b": first + 1, "order": 1} for first in (0, 2, 4)],
            "notes": [
                {"text": f"Label {index}", "x": index * 20, "y": 40}
                for index in range(4)
            ],
            "arrows": [
                {"kind": "arrow", "start": [0, 20], "end": [40, 20]},
                {"kind": "equilibrium", "start": [60, 20], "end": [100, 20]},
            ],
            "ts_brackets": [
                {
                    "bracket_kind": "square_pair",
                    "left": 30,
                    "top": -20,
                    "right": 70,
                    "bottom": 20,
                }
            ],
        }
    )


def _request() -> dict[str, Any]:
    return {
        "format": "chemvas-scheme-layout",
        "version": 1,
        "source_sha256": _HASH,
        "rows": [
            {
                "blocks": [
                    {"atoms": [0, 1], "captions": [0], "anchor_atom": 0},
                    {
                        "atoms": [2, 3],
                        "captions": [1],
                        "items": [["ts_brackets", 0]],
                    },
                ],
                "arrows": [0],
            }
        ],
    }


def _validate(state: dict[str, Any], request: dict[str, Any]):
    return validate_layout_request(state, request, source_sha256=_HASH)


def test_explicit_comparison_and_caption_style_options_are_immutable() -> None:
    state, request = _state(), _request()
    request["rows"][0]["column_group"] = "controls"
    request.update(caption_alignment="structure", arrow_color="#12aBcD")
    before = deepcopy(state), deepcopy(request)
    result = _validate(state, request)
    assert result.rows[0].column_group == "controls"
    assert result.caption_alignment == "structure"
    assert result.arrow_color == "#12aBcD"
    assert (state, request) == before
    with pytest.raises(FrozenInstanceError):
        result.rows[0].column_group = "changed"


@pytest.mark.parametrize("value", [None, False, 1, [], {}, "", " ", "x" * 65, "a\nb"])
def test_invalid_column_group_fails_closed(value) -> None:
    request = _request()
    request["rows"][0]["column_group"] = value
    with pytest.raises(ValueError, match="column_group"):
        _validate(_state(), request)


def test_column_group_bounds_and_mismatched_row_lengths() -> None:
    request = _request()
    request["rows"][0]["column_group"] = "x" * 64
    assert _validate(_state(), request).rows[0].column_group == "x" * 64
    request["rows"].append({"blocks": [{"atoms": [4, 5]}], "column_group": "x" * 64})
    with pytest.raises(ValueError, match="same number of blocks"):
        _validate(_state(), request)
    request["rows"][1]["column_group"] = "other"
    assert len(_validate(_state(), request).rows) == 2


@pytest.mark.parametrize("value", [None, False, 1, [], {}, "", "center", "Row"])
def test_invalid_caption_alignment_fails_closed(value) -> None:
    request = _request()
    request["caption_alignment"] = value
    with pytest.raises(ValueError, match="caption_alignment"):
        _validate(_state(), request)


@pytest.mark.parametrize("value", [None, False, 1, [], {}, "red", "#12", "#12345678"])
def test_invalid_arrow_color_fails_closed(value) -> None:
    request = _request()
    request["arrow_color"] = value
    with pytest.raises(ValueError, match="arrow_color"):
        _validate(_state(), request)


@pytest.mark.parametrize(
    "field,value", [("caption_alignment", "row"), ("arrow_color", "#123")]
)
def test_align_y_rejects_explicit_arrangement_style_options(field, value) -> None:
    request = _align_request()
    request[field] = value
    with pytest.raises(ValueError, match="align-y"):
        _validate(_state(), request)


def test_align_y_rejects_column_groups_and_color_requires_scoped_arrows() -> None:
    request = _align_request()
    request["rows"][0]["column_group"] = "controls"
    with pytest.raises(ValueError, match="align-y"):
        _validate(_state(), request)
    request = _request()
    request["rows"][0].pop("arrows")
    request["arrow_color"] = "#123"
    with pytest.raises(ValueError, match="requires at least one row arrow"):
        _validate(_state(), request)


def test_request_is_immutable_and_validation_preserves_source() -> None:
    state, request = _state(), _request()
    before_state, before_request = deepcopy(state), deepcopy(request)
    result = _validate(state, request)

    assert (result.gap, result.row_gap, result.caption_gap, result.line_gap) == (
        40,
        30,
        10,
        4,
    )
    assert result.source_sha256 == _HASH
    assert result.rows[0].blocks[0].anchor_atom == 0
    assert result.rows[0].blocks[1].items == (("ts_brackets", 0),)
    assert result.rows[0].arrows == (0,)
    with pytest.raises(FrozenInstanceError):
        result.gap = 5  # type: ignore[misc]
    request["rows"][0]["blocks"][0]["atoms"].append(5)
    assert result.rows[0].blocks[0].atoms == (0, 1)
    assert state == before_state
    assert before_request["rows"][0]["blocks"][0]["atoms"] == [0, 1]


def test_layout_validation_checks_groups_without_copying_them(monkeypatch):
    state = _state()
    state["groups"] = [{"atoms": [4, 5], "items": [["notes", 2]]}]

    def unexpected_copy(_value):
        raise AssertionError("validation copied output groups")

    monkeypatch.setattr(service, "deepcopy", unexpected_copy)
    _validate(state, _request())
    _validate(state, _align_request())
    state["groups"][0]["atoms"].append(0)
    with pytest.raises(ValueError, match="split an existing group"):
        _validate(state, _align_request())


def test_groups_replace_wholly_contained_and_preserve_untouched() -> None:
    state = _state()
    state["groups"] = [
        {"atoms": [4, 5], "items": [["notes", 2]]},
        {"atoms": [0, 1], "items": [["notes", 0]]},
        {"atoms": [], "items": [["arrows", 0]]},
    ]
    original = deepcopy(state)
    result = _validate(state, _request())
    groups = merged_layout_groups(state, result)

    assert groups == [
        {"atoms": [4, 5], "items": [["notes", 2]]},
        {"atoms": [], "items": [["arrows", 0]]},
        {"atoms": [0, 1], "items": [["notes", 0]]},
        {"atoms": [2, 3], "items": [["ts_brackets", 0], ["notes", 1]]},
    ]
    build_document_payload({**state, "groups": groups}, CANVAS_FILE_VERSION)
    groups[0]["atoms"].append(0)
    assert state == original


@pytest.mark.parametrize(
    "group",
    [
        {"atoms": [0, 1], "items": [["notes", 2]]},
        {"atoms": [0, 1, 2, 3], "items": []},
        {"atoms": [], "items": [["notes", 0], ["notes", 1]]},
    ],
)
def test_existing_group_cannot_be_partly_moved_or_split(group) -> None:
    state = _state()
    state["groups"] = [group]
    with pytest.raises(ValueError, match="split an existing group"):
        _validate(state, _request())


def test_row_arrow_cannot_escape_mixed_group() -> None:
    state = _state()
    state["groups"] = [{"atoms": [], "items": [["arrows", 0], ["notes", 2]]}]
    with pytest.raises(ValueError, match="row arrow belongs to a mixed group"):
        _validate(state, _request())


def test_layout_normalizes_decimal_ids_and_preserves_bond_diagnostic_order():
    state = _state()
    model = state["model"]
    model["atoms"] = {str(key).zfill(3): atom for key, atom in model["atoms"].items()}
    model["bonds"][0].update(a="001", b="000")
    request = _request()
    assert _validate(state, request) == _validate(_state(), request)
    request["rows"][0]["blocks"][0]["atoms"] = [0]
    with pytest.raises(ValueError, match="bond 1–0 would cross"):
        _validate(state, request)


def test_explicit_block_can_include_several_complete_components() -> None:
    request = _request()
    request["rows"][0]["blocks"][0]["atoms"] = [0, 1, 4, 5]
    assert _validate(_state(), request).rows[0].blocks[0].atoms == (0, 1, 4, 5)


@pytest.mark.parametrize("atoms", [[0], [0, 1, 4]])
def test_blocks_cannot_cut_connected_structure(atoms) -> None:
    request = _request()
    request["rows"][0]["blocks"][0]["atoms"] = atoms
    with pytest.raises(ValueError, match="whole connected structures"):
        _validate(_state(), request)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("atoms", [0, 0, 1], "duplicate atom"),
        ("atoms", [0, 1, 2, 3], "duplicate atom"),
        ("atoms", [0, 1, 99], "unknown atom"),
        ("atoms", [True, 1], "integer indices"),
        ("atoms", [], "non-empty"),
        ("captions", [0, 0], "duplicate scene item"),
        ("captions", [1], "duplicate scene item"),
        ("captions", [99], "unknown scene item"),
        ("items", [["notes", 0]], "duplicate scene item"),
        ("items", [["arrows", 0]], "item kind"),
        ("items", [["ts_brackets", 99]], "unknown scene item"),
        ("items", [["notes", True]], "non-negative integer"),
        ("items", [["notes"]], "references"),
        ("anchor_atom", 2, "anchor_atom"),
        ("anchor_atom", True, "anchor_atom"),
        ("anchor_atom", None, "anchor_atom"),
        ("inferred_role", "reactant", "unknown keys"),
    ],
)
def test_invalid_block_fields_fail_closed(field, value, error) -> None:
    request = _request()
    request["rows"][0]["blocks"][0][field] = value
    with pytest.raises(ValueError, match=error):
        _validate(_state(), request)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("gap", True),
        ("gap", None),
        ("gap", "2"),
        ("gap", -1),
        ("gap", 10001),
        ("gap", float("nan")),
        ("gap", float("inf")),
        ("gap", 10**400),
        # The other distances share gap's validator. Each still reads its own
        # field, so each is checked with an explicit null and a bad number.
        ("row_gap", None),
        ("row_gap", -1),
        ("caption_gap", None),
        ("caption_gap", -1),
        ("line_gap", None),
        ("line_gap", -1),
    ],
)
def test_invalid_gap_values_are_rejected(field, value) -> None:
    request = _request()
    request[field] = value
    with pytest.raises(ValueError, match=f"{field} must be finite"):
        _validate(_state(), request)


def test_gap_lower_bounds_and_upper_boundary() -> None:
    request = _request()
    request.update(gap=10000, row_gap=0, caption_gap=0, line_gap=0)
    assert _validate(_state(), request).row_gap == 0
    request["gap"] = 0
    with pytest.raises(ValueError, match="greater than 0"):
        _validate(_state(), request)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("version", True, "version must be 1"),
        ("version", 2, "version must be 1"),
        ("format", "other", "layout format"),
        ("source_sha256", "A" * 64, "lowercase hexadecimal"),
        ("source_sha256", "b" * 64, "exact input document bytes"),
        ("rows", [], "non-empty"),
        ("rows", {}, "JSON array"),
        ("invented", True, "unknown keys"),
    ],
)
def test_invalid_root_request_rejected(field, value, error) -> None:
    request = _request()
    request[field] = value
    with pytest.raises(ValueError, match=error):
        _validate(_state(), request)


@pytest.mark.parametrize("field", ["calculation_plan", "perspective"])
def test_unsupported_scientific_state_is_not_silently_removed(field) -> None:
    state = _state()
    state[field] = {"preserved": "source data"}
    original = deepcopy(state)
    with pytest.raises(ValueError, match="adjust this document manually.*No"):
        _validate(state, _request())
    assert state == original


@pytest.mark.parametrize("arrows", [[], [0, 1], [99]])
def test_invalid_row_arrow_references(arrows) -> None:
    request = _request()
    request["rows"][0]["arrows"] = arrows
    with pytest.raises(ValueError, match="minus one|unknown scene item"):
        _validate(_state(), request)


def test_row_arrows_are_optional_and_labeled_equilibrium_is_supported() -> None:
    state, request = _state(), _request()
    state["arrows"][1]["labels"] = {"above": "THF", "below": "298 K"}
    request["rows"][0]["arrows"] = [1]
    assert _validate(state, request).rows[0].arrows == (1,)
    del request["rows"][0]["arrows"]
    assert _validate(state, request).rows[0].arrows == ()


@pytest.mark.parametrize(
    "arrow",
    [
        {"kind": "arrow", "start": [0, 0], "end": [0, 0]},
        {"kind": "arrow", "start": [40, 0], "end": [0, 0]},
        {"kind": "arrow", "start": [0, 0], "end": [40, 1]},
        {
            "kind": "curved_single",
            "start": [0, 0],
            "end": [40, 0],
            "control": [20, 20],
            "double": False,
        },
    ],
)
def test_unsupported_arrow_orientation_is_actionable(arrow) -> None:
    state = _state()
    state["arrows"][0] = arrow
    with pytest.raises(ValueError, match="left-to-right horizontal"):
        _validate(state, _request())


def test_duplicate_arrow_across_rows_is_rejected() -> None:
    request = _request()
    request["rows"][0]["blocks"] = [{"atoms": [0, 1]}, {"atoms": [2, 3]}]
    request["rows"].append(
        {"blocks": [{"atoms": [4, 5]}, {"atoms": [0, 1]}], "arrows": [0]}
    )
    # Make four disjoint structures so the duplicate arrow is the first defect.
    state = _state()
    state["model"]["atoms"]["6"] = {
        "element": "C",
        "x": 120,
        "y": 0,
        "color": "#000000",
        "explicit_label": False,
    }
    state["model"]["next_atom_id"] = 7
    request["rows"][1]["blocks"][1]["atoms"] = [6]
    with pytest.raises(ValueError, match="duplicate scene item reference arrows"):
        _validate(state, request)


def test_resource_limits_include_totals_across_rows(monkeypatch) -> None:
    state, request = _state(), _request()
    monkeypatch.setattr(service, "MAX_LAYOUT_BLOCKS", 1)
    request["rows"] = [
        {"blocks": [{"atoms": [0, 1]}]},
        {"blocks": [{"atoms": [2, 3]}]},
    ]
    with pytest.raises(ValueError, match="at most 1 blocks"):
        _validate(state, request)
    monkeypatch.setattr(service, "MAX_LAYOUT_BLOCKS", 128)
    monkeypatch.setattr(service, "MAX_LAYOUT_ROWS", 1)
    with pytest.raises(ValueError, match="rows may contain at most 1"):
        _validate(state, request)
    monkeypatch.setattr(service, "MAX_LAYOUT_ROWS", 128)
    monkeypatch.setattr(service, "MAX_LAYOUT_REFERENCES", 3)
    with pytest.raises(ValueError, match="at most 3 atoms"):
        _validate(state, request)


def test_scene_reference_total_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(service, "MAX_LAYOUT_REFERENCES", 4)
    request = _request()
    request["rows"][0]["blocks"][0]["items"] = [["notes", 2]]
    with pytest.raises(ValueError, match="at most 4 scene items"):
        _validate(_state(), request)


@pytest.mark.parametrize(
    "value", [None, True, "200", 0, -1, 100001, float("nan"), float("inf"), 10**400]
)
def test_max_row_width_requires_positive_bounded_canvas_distance(value) -> None:
    request = _request()
    request["max_row_width"] = value
    with pytest.raises(ValueError, match="max_row_width must be finite"):
        _validate(_state(), request)


def test_max_row_width_is_optional_without_changing_defaults() -> None:
    request = _request()
    assert _validate(_state(), request).max_row_width is None
    request["max_row_width"] = 100000
    assert _validate(_state(), request).max_row_width == 100000


@pytest.mark.parametrize(
    "field", ["gap", "row_gap", "caption_gap", "line_gap", "max_row_width"]
)
def test_decimal_json_distances_use_canonical_numeric_contract(field) -> None:
    request = _request()
    request[field] = Decimal("229.39")
    assert getattr(_validate(_state(), request), field) == pytest.approx(229.39)


@pytest.mark.parametrize(
    "value",
    [
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal(-1),
        Decimal("1E100000000"),
    ],
)
def test_invalid_decimal_distances_fail_closed(value) -> None:
    request = _request()
    request["max_row_width"] = value
    with pytest.raises(ValueError, match="max_row_width must be finite"):
        _validate(_state(), request)


def test_decimal_numbers_do_not_relax_identity_fields() -> None:
    request = _request()
    request["version"] = Decimal(1)
    with pytest.raises(ValueError, match="version must be 1"):
        _validate(_state(), request)
    request["version"] = 1
    request["rows"][0]["blocks"][0]["atoms"] = [Decimal(0), 1]
    with pytest.raises(ValueError, match="integer indices"):
        _validate(_state(), request)


def test_wrap_exact_fit_and_just_below_keep_incoming_arrow_with_target() -> None:
    assert wrap_layout_row([40, 50], [20], gap=5, max_row_width=120) == ((0, 2),)
    assert wrap_layout_row([40, 50], [20], gap=5, max_row_width=119.999) == (
        (0, 1),
        (1, 2),
    )
    # The second line needs only arrow + gap + target, not another leading gap.
    assert wrap_layout_row([40, 50], [20], gap=5, max_row_width=75) == ((0, 1), (1, 2))


def test_wrap_repeated_continuations_preserve_every_source_index() -> None:
    slices = wrap_layout_row(
        [40, 50, 60, 40, 35], [20, 15, 25, 20], gap=5, max_row_width=130
    )
    assert slices == ((0, 2), (2, 3), (3, 4), (4, 5))
    assert [index for start, stop in slices for index in range(start, stop)] == list(
        range(5)
    )
    arrows = [
        index for start, stop in slices for index in range(max(0, start - 1), stop - 1)
    ]
    assert arrows == list(range(4))
    assert all(start < stop for start, stop in slices)


def test_wrap_gallery_without_arrows_and_single_block() -> None:
    assert wrap_layout_row([40, 50, 60], [], gap=5, max_row_width=95) == (
        (0, 2),
        (2, 3),
    )
    assert wrap_layout_row([40], [], gap=5, max_row_width=40) == ((0, 1),)


@pytest.mark.parametrize(
    ("blocks", "arrows", "width", "error"),
    [
        ([120, 50], [20], 100, "block 0 requires width"),
        ([40, 80], [20], 100, "incoming arrow 0 and block 1 require width"),
        ([40, 101], [], 100, "block 1 require width"),
        ([], [], 100, "1 to 128"),
        ([40, 50, 60], [20], 100, "blocks minus one"),
        ([40, float("nan")], [], 100, "finite and positive"),
        ([40, 50], [0], 100, "finite and positive"),
    ],
)
def test_wrap_rejects_indivisible_or_invalid_units(
    blocks, arrows, width, error
) -> None:
    with pytest.raises(ValueError, match=error):
        wrap_layout_row(blocks, arrows, gap=5, max_row_width=width)


def test_mixed_connectors_keep_captions_per_structure_and_arrow_projection():
    state, request = _state(), _request()
    state["notes"][2]["text"] = "+"
    row = request["rows"][0]
    row.pop("arrows")
    row["blocks"].append({"atoms": [4, 5], "captions": [3]})
    row["connectors"] = [["notes", 2], ["arrows", 0]]
    result = _validate(state, request)
    assert result.rows[0].connectors == (("notes", 2), ("arrows", 0))
    assert result.rows[0].arrows == (0,)
    assert [b.captions for b in result.rows[0].blocks] == [(0,), (1,), (3,)]


@pytest.mark.parametrize(
    "note,expected",
    [
        ({"text": " + "}, True),
        ({"text": "A+B"}, False),
        ({"text": "+", "html": "<p>other</p>"}, False),
        (
            {
                "text": "ignored",
                "html": "<html><head><style>p{}</style></head><body><p><b>+</b></p></body></html>",
            },
            True,
        ),
        ({"text": "+", "html": "<p>+</p><p>+</p>"}, False),
    ],
)
def test_plus_connector_matches_displayed_note(note, expected):
    assert service.is_plus_connector_note(note) is expected


@pytest.mark.parametrize(
    "case,error",
    [
        ("both", "both arrows and connectors"),
        ("count", "blocks minus one"),
        ("caption", "duplicate scene item"),
        ("not_plus", "only a "),
        ("mixed_group", "mixed group"),
        ("align", "not used by align-y"),
    ],
)
def test_plus_connectors_fail_closed(case, error):
    state, request = _state(), _request()
    state["notes"][2]["text"] = "+"
    row = request["rows"][0]
    row.pop("arrows")
    row["connectors"] = [["notes", 2]]
    if case == "both":
        row["arrows"] = [0]
    if case == "count":
        row["connectors"] = []
    if case == "caption":
        row["blocks"][0]["captions"].append(2)
    if case == "not_plus":
        state["notes"][2]["text"] = "condition"
    if case == "mixed_group":
        state["groups"] = [{"atoms": [], "items": [["notes", 2], ["notes", 3]]}]
    if case == "align":
        request["mode"] = "align-y"
        row["blocks"][0].pop("anchor_atom")
    with pytest.raises(ValueError, match=error):
        _validate(state, request)


def test_wrapping_keeps_plus_run_and_incoming_arrow_together():
    assert wrap_layout_row(
        [30, 30, 30], [10, 20], gap=5, max_row_width=85, keep_with_next=[True, False]
    ) == ((0, 2), (2, 3))
    with pytest.raises(ValueError, match="plus-connected"):
        wrap_layout_row(
            [30, 30, 30],
            [10, 20],
            gap=5,
            max_row_width=79,
            keep_with_next=[True, False],
        )
    with pytest.raises(ValueError, match="plus-connected"):
        wrap_layout_row(
            [30, 30, 30],
            [20, 10],
            gap=5,
            max_row_width=100,
            keep_with_next=[False, True],
        )


@pytest.mark.parametrize("html", ["<ul><li>+</li></ul>", "<ol><li>+</li></ol>"])
def test_plus_connector_rejects_rich_text_list_markers(html):
    state, request = _state(), _request()
    state["notes"][2].update(text="+", html=html)
    assert not service.is_plus_connector_note(state["notes"][2])
    row = request["rows"][0]
    row.pop("arrows")
    row["connectors"] = [["notes", 2]]
    with pytest.raises(ValueError, match="only a"):
        _validate(state, request)

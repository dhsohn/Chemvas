import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from chemvas.features.cdxml_document import embed_document, parse_cdxml_document

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MOVE = {"op": "move_note", "note_index": 1, "x": -119, "y": 31}


@pytest.fixture
def verify(monkeypatch):
    monkeypatch.syspath_prepend(str(EXAMPLES))
    from repair_guard import verify_moves

    return verify_moves


def _save(path, root, state):
    path.write_bytes(embed_document(ET.tostring(root, encoding="utf-8"), state))
    return path


@pytest.fixture
def pair(tmp_path):
    raw = (EXAMPLES / "first-scheme.cdxml").read_bytes()
    state = parse_cdxml_document(raw).state
    root = ET.fromstring(raw)
    page = root.find("page")
    for index, text in enumerate(("1a", "2a")):
        state["notes"].append(
            {"x": -152.0, "y": 31.0, "text": text, "html": f"<p>{text}</p>"}
        )
        caption = ET.SubElement(
            page, "t", id=str(24 + index), p="273 346.078125", InterpretChemically="no"
        )
        ET.SubElement(caption, "s", font="3", size="15").text = text
    before = _save(tmp_path / "before.cdxml", root, state)
    state["notes"][1]["x"] = -119.0
    page.findall("t")[1].set("p", "306 346.078125")
    return before, tmp_path / "after.cdxml", root, state


def test_verified_digest_survives_reverse_move(pair, verify):
    before, path, root, state = pair
    after = _save(path, root, state)
    digest = verify(before, after, [MOVE])
    assert re.fullmatch("[0-9a-f]{64}", digest)
    assert verify(after, before, [dict(MOVE, x=-152)]) == digest


@pytest.mark.parametrize(
    ("selector", "field", "value"),
    [
        (".//b", "Order", "1"),
        (".//b", "B", "8"),
        (".//b", "Display", "WedgeBegin"),
        (".//n", "Element", "7"),
        (".//n", "Charge", "1"),
        (".//n", "Isotope", "13"),
        (".//n", "p", "543.505693262 287.5"),
        ("./page/t[1]", "p", "274 346.078125"),
        ("./page/t[2]", "p", "273 346.078125"),
    ],
)
def test_rebound_snapshot_cannot_hide_native_edit(pair, verify, selector, field, value):
    before, path, root, state = pair
    root.find(selector).set(field, value)
    after = _save(path, root, state)
    assert parse_cdxml_document(after.read_bytes()).has_snapshot
    with pytest.raises(ValueError):
        verify(before, after, [MOVE])


@pytest.mark.parametrize("change", ["html", "other_note", "target", "metadata"])
def test_reject_unrequested_saved_state(pair, verify, change):
    before, path, root, state = pair
    if change == "html":
        state["notes"][1]["html"] = "<b>2a</b>"
    elif change == "other_note":
        state["notes"][0]["y"] += 1
    elif change == "target":
        state["notes"][1]["x"] += 1
    else:
        state["last_smiles_input"] = "CCO"
    after = _save(path, root, state)
    with pytest.raises(ValueError):
        verify(before, after, [MOVE])


@pytest.mark.parametrize(
    "operations",
    [
        [],
        [MOVE, MOVE],
        [dict(MOVE, note_index=True)],
        [dict(MOVE, note_index=-1)],
        [dict(MOVE, x=float("nan"))],
        [dict(MOVE, op="move_atom")],
        [dict(MOVE, text="changed")],
    ],
)
def test_reject_invalid_moves(pair, verify, operations):
    before, path, root, state = pair
    after = _save(path, root, state)
    with pytest.raises(ValueError):
        verify(before, after, operations)

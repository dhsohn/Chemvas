"""Check saved note moves against both editable state and native CDXML."""

import hashlib
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

from chemvas.features.cdxml_document import parse_cdxml_document


def _load(path):
    raw = path.read_bytes()
    state = parse_cdxml_document(raw).state
    # A valid snapshot can mask changes in the XML consumed by other editors.
    root = ET.fromstring(raw.decode("utf-8-sig"))
    captions = root.findall("./page/t")
    if len(captions) != len(state["notes"]):
        raise ValueError("Cannot match native captions to saved notes")
    return state, root, captions


def _moves(operations, notes):
    if not isinstance(operations, list) or not operations:
        raise ValueError("Expected a nonempty list of note moves")
    moves = {}
    for op in operations:
        if (
            not isinstance(op, dict)
            or op.keys() != {"op", "note_index", "x", "y"}
            or op["op"] != "move_note"
        ):
            raise ValueError("Expected only move_note operations")
        index = op["note_index"]
        if type(index) is not int or not 0 <= index < len(notes) or index in moves:
            raise ValueError("Invalid or repeated note index")
        point = op["x"], op["y"]
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in point):
            raise ValueError("Expected finite note coordinates")
        if point == (notes[index]["x"], notes[index]["y"]):
            raise ValueError("Note position must change")
        moves[index] = point
    return moves


def _json(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode()


def _position(caption):
    x, y = map(float, caption.attrib.pop("p").split())
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("Invalid native caption coordinates")
    return x, y


def _check_position(index, start, target, origin, end):
    # Native text uses a page baseline offset. Only the displacement
    # should change, subject to the writer's decimal rounding.
    for a, b, x, y in zip(start, target, origin, end, strict=True):
        delta = b - a
        if not math.isfinite(delta) or not math.isclose(
            y - x, delta, rel_tol=0, abs_tol=2e-9 if delta else 0
        ):
            raise ValueError(f"Unexpected native position for note {index}")


def verify_moves(before: Path, after: Path, operations: list[dict]) -> str:
    """Return a position-independent digest only for verified note moves."""
    try:
        old, native, captions = _load(before)
        new, saved, revised = _load(after)
        moves = _moves(operations, old["notes"])
        pairs = zip(old["notes"], new["notes"], strict=True)
        for i, (note, result) in enumerate(pairs):
            start = note.pop("x"), note.pop("y")
            target = moves.get(i, start)
            actual = result.pop("x"), result.pop("y")
            if actual != target or any(type(v) not in (int, float) for v in actual):
                raise ValueError(f"Unexpected saved position for note {i}")
            _check_position(
                i, start, target, _position(captions[i]), _position(revised[i])
            )

        if _json(old) != _json(new):
            raise ValueError("Saved document changed beyond note coordinates")
        xml = ET.canonicalize(ET.tostring(native, encoding="unicode"))
        if xml != ET.canonicalize(ET.tostring(saved, encoding="unicode")):
            raise ValueError("Native CDXML changed beyond note coordinates")
        return hashlib.sha256(_json(old) + b"\0" + xml.encode()).hexdigest()
    except (
        OSError,
        LookupError,
        TypeError,
        ArithmeticError,
        RecursionError,
        ET.ParseError,
    ) as exc:
        raise ValueError(f"Cannot verify saved note moves: {exc}") from exc

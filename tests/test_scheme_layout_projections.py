"""Guard source artwork reuse when layout renders with another system font."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.scheme_layout import retain_layout_artwork

SOURCE = Path(__file__).resolve().parents[1] / "examples" / "first-scheme.cdxml"


@pytest.mark.parametrize(
    "mismatch",
    [
        "same-font",
        "missing-index",
        "other-object",
        "resized",
        "bad-png",
        "wrong-raster-size",
        "wrong-position",
        "changed-preview",
        "changed-text",
        "changed-identity",
    ],
)
def test_unmatched_preview_uses_current_render(mismatch: str) -> None:
    raw = SOURCE.read_bytes()
    state = parse_cdxml_document(raw).state
    original = ET.fromstring(raw)
    moved = ET.fromstring(raw)
    old = original.findall("./page/embeddedobject")[-1]
    new = moved.findall("./page/embeddedobject")[-1]
    indices = {old.attrib["id"]: 0}
    if mismatch != "same-font":
        for font in original.findall("./fonttable/font"):
            font.set("name", "Chemvas Fixture Font")
    # Change the extent, as when substituting a font on a different system.
    box = old.attrib["BoundingBox"].split()
    box[1] = str(float(box[1]) - 0.01)
    old.set("BoundingBox", " ".join(box))
    if mismatch == "missing-index":
        indices.clear()
    elif mismatch == "other-object":
        original.findall("./page/embeddedobject")[0].set("PNG", old.attrib["PNG"])
    elif mismatch == "resized":
        new.set("BoundingBox", "370 260 470 330")
    elif mismatch == "bad-png":
        old.set("PNG", "0000")
    elif mismatch == "wrong-raster-size":
        old.set("PNG", original.findall("./page/embeddedobject")[0].attrib["PNG"])
    elif mismatch == "wrong-position":
        old.set("BoundingBox", "0 0 93.5 54.71")
    elif mismatch == "changed-preview":
        new.set("PNG", "0000")
    elif mismatch == "changed-text":
        next(original.iter("s")).text = "Cl"
    elif mismatch == "changed-identity":
        new.set("id", "700")
    output = ET.tostring(moved)
    assert (
        retain_layout_artwork(ET.tostring(original), raw, output, state, indices)
        == output
    )

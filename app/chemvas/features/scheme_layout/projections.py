"""Preserve labeled arrow artwork across font substitutions in scheme layout."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from typing import Any, cast

from chemvas.domain.document.images import image_state_from_bytes
from chemvas.features.cdxml_document import embed_document


def _box(element: ET.Element) -> list[float]:
    box = [float(v) for v in element.attrib["BoundingBox"].split()]
    if (
        len(box) != 4
        or not all(map(math.isfinite, box))
        or box[2] <= box[0]
        or box[3] <= box[1]
    ):
        raise ValueError("Invalid preview bounds")
    return box


def _translate_preview(
    original: ET.Element,
    local: ET.Element,
    moved: ET.Element,
    arrow: dict[str, Any],
    page: ET.Element,
) -> None:
    before, after = _box(local), _box(moved)
    delta = [end - start for start, end in zip(before, after, strict=True)]
    if not all(
        math.isclose(delta[i], delta[i + 2], abs_tol=1e-8, rel_tol=0) for i in (0, 1)
    ):
        raise ValueError("Preview was resized")
    box = _box(original)
    translated = [v + delta[i % 2] for i, v in enumerate(box)]
    # A projection must still contain its own shaft in page coordinates.
    if not arrow.get("labels"):
        raise ValueError("Expected a labeled arrow")
    for x, y in (arrow["start"], arrow["end"]):
        x += float(page.attrib["Width"]) / 2
        y += float(page.attrib["Height"]) / 2
        if not (
            translated[0] <= x <= translated[2] and translated[1] <= y <= translated[3]
        ):
            raise ValueError("Arrow does not fit its preview")
    png = original.attrib["PNG"]
    image = image_state_from_bytes(bytes.fromhex(png))
    if image["mime_type"] != "image/png":
        raise ValueError("Expected a PNG preview")
    width, height = box[2] - box[0], box[3] - box[1]
    scale = min(4, 4096 / max(width, height))
    if not (
        abs(cast("int", image["pixel_width"]) - width * scale) < 1.000001
        and abs(cast("int", image["pixel_height"]) - height * scale) < 1.000001
    ):
        raise ValueError("Mismatched preview dimensions")
    moved.set("PNG", png)
    moved.set("BoundingBox", " ".join(map(str, translated)))


def retain_layout_artwork(
    source: bytes,
    local: bytes,
    output: bytes,
    state: dict[str, Any],
    arrow_indices: dict[str, int],
) -> bytes:
    """Preserve source fonts and translated previews for matching snapshots.

    Compare the source with a local rendering before moving anything. Only
    font names and labeled arrow previews may differ. Use the two local
    renderings to identify translations without assuming a label's height.
    """
    original = ET.fromstring(source.decode("utf-8-sig"))
    before = ET.fromstring(local)
    after = ET.fromstring(output)
    page = after.find("page")
    if page is None:
        return output
    substituted = False
    try:
        for old, start, end in zip(
            original.iter(), before.iter(), after.iter(), strict=True
        ):
            if (
                old.tag != start.tag
                or start.tag != end.tag
                or old.text != start.text
                or len(old) != len(start)
                or len(start) != len(end)
                or start.get("id") != end.get("id")
            ):
                return output
            if old.tag == "page" and not substituted:
                return output
            if old.tag == "embeddedobject":
                if end.attrib != {
                    **start.attrib,
                    "BoundingBox": end.attrib["BoundingBox"],
                }:
                    return output
                if old.attrib != start.attrib:
                    if old.attrib != {
                        **start.attrib,
                        "PNG": old.attrib["PNG"],
                        "BoundingBox": old.attrib["BoundingBox"],
                    }:
                        return output
                    index = arrow_indices[start.attrib["id"]]
                    _translate_preview(old, start, end, state["arrows"][index], page)
            elif old.attrib != start.attrib:
                if old.tag != "font" or start.attrib != end.attrib:
                    return output
                name = old.attrib["name"]
                if not name or old.attrib != {**start.attrib, "name": name}:
                    return output
                end.set("name", name)
                substituted = True
    except (IndexError, KeyError, ValueError):
        return output
    return embed_document(
        ET.tostring(after, encoding="utf-8", xml_declaration=True), state
    )

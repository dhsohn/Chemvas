"""Qt-free interpretation of native atom label anchors and style runs."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

from chemvas.domain.document.cdxml_source import parse_native_xml


def label_offset(node: ET.Element, text: ET.Element) -> tuple[float, float]:
    position = [float(v) for v in text.attrib["p"].split()]
    origin = [float(v) for v in node.get("p", "").split()]
    if (
        len(position) != 2
        or len(origin) != 2
        or not all(math.isfinite(v) for v in position + origin)
    ):
        raise ValueError("Invalid native atom label position.")
    return position[0] - origin[0], position[1] - origin[1]


def label_alignment(text: ET.Element) -> str:
    # Justification alone does not request automatic formula reversal.
    return text.get("LabelAlignment", "Left")


def native_label_font(root: ET.Element) -> str:
    generated = (
        root.get("CreationProgram") == "Chemvas"
        and root.find("fonttable/font[@id='0']") is not None
    )
    return root.get("LabelFont", "0" if generated else "3")


def ensure_font_id(root: ET.Element, family: str) -> str:
    """Reuse a family in this document, without rebinding existing font IDs."""
    table = root.find("fonttable")
    if table is None:
        table = ET.Element("fonttable")
        root.insert(0, table)
    if native_label_font(root) == "3" and table.find("font[@id='3']") is None:
        ET.SubElement(table, "font", id="3", name="Arial", charset="utf-8")
    fonts = table.findall("font")
    for font in fonts:
        if font.get("name") == family:
            return font.attrib["id"]
    # Keep the implicit Arial slot available for native labels without a table.
    highest = max((int(font.attrib["id"]) for font in fonts), default=0)
    identity = str(max(highest, 3) + 1)
    ET.SubElement(table, "font", id=identity, name=family, charset="utf-8")
    return identity


def label_fonts(root: ET.Element) -> dict[str, str]:
    return {
        e.attrib["id"]: e.get("name", "Arial")
        for e in root.findall("./fonttable/font")
        if "id" in e.attrib
    }


def label_run(
    root: ET.Element, fonts: dict[str, str], run: ET.Element
) -> tuple[str, str, float, int]:
    size = float(run.get("size", root.get("LabelSize", "10")))
    if not 0 < size <= 1000:
        raise ValueError("Invalid native atom label size.")
    family = fonts.get(run.get("font", root.get("LabelFont", "")), "Arial")
    # Native CDXML omits face=0 even under LabelFace=96.
    return run.text or "", family, size, int(run.get("face", "0"))


def _coalesced_runs(
    runs: list[tuple[str, str, float, int]],
) -> tuple[tuple[str, str, float, int], ...]:
    """Join same-style neighbours so formula rules see what one run would hold."""
    merged: list[tuple[str, str, float, int]] = []
    for text, family, size, face in runs:
        if merged and merged[-1][1:] == (family, size, face):
            text = merged.pop()[0] + text
        merged.append((text, family, size, face))
    return tuple(merged)


@dataclass(frozen=True)
class NativeAtomLabel:
    text: str
    offset: tuple[float, float]
    runs: tuple[tuple[str, str, float, int], ...]
    alignment: str
    justification: str
    line_height: float | None
    rotation: float = 0.0
    automatic_display: bool = True
    chemvas_formula: bool = False
    marks: tuple[tuple[NativeAtomLabel, str], ...] = ()


def _attached_marks(
    root: ET.Element, node: ET.Element, fonts: dict[str, str]
) -> tuple[tuple[NativeAtomLabel, str], ...]:
    """Read the visible signs stored separately from the chemical definition."""
    marks = []
    for tag in node.findall("objecttag[@Name='chemvasMark']"):
        text = tag.find("t")
        if (
            text is None
            or not text.get("p")
            or any(e.get("Visible") == "no" for e in (node, tag, text))
        ):
            continue
        runs = tuple(label_run(root, fonts, run) for run in text.findall("s"))
        glyph = "".join(run[0] for run in runs)
        if glyph not in {"+", "-", "−"}:
            continue
        run = text.find("s")
        assert run is not None
        color_index = int(run.get("color", text.get("color", node.get("color", "3"))))
        if color_index in {0, 1}:
            color = ("#000000", "#ffffff")[color_index]
        elif root.find("colortable") is None and color_index in {2, 3}:
            color = ("#ffffff", "#000000")[color_index - 2]
        else:
            palette = root.findall("colortable/color")
            if not 2 <= color_index < len(palette) + 2:
                raise ValueError("CDXML references a missing color")
            entry = palette[color_index - 2]
            color = "#" + "".join(
                f"{round(float(entry.attrib[k]) * 255):02x}" for k in ("r", "g", "b")
            )
        mark = NativeAtomLabel(
            glyph,
            label_offset(node, text),
            runs,
            "Left",
            text.get("Justification", "Left"),
            None,
            automatic_display=False,
        )
        marks.append((mark, color))
    return tuple(marks)


def native_atom_labels(state: dict[str, Any]) -> dict[int, NativeAtomLabel]:
    source = state.get("cdxml_source")
    if source is None:
        return {}
    root = parse_native_xml(source["xml"])
    nodes = {e.get("id"): e for e in root.iter("n")}
    fonts = label_fonts(root)
    labels = {}
    for atom_id, native_id in source["atoms"].items():
        node = nodes[native_id]
        text = node.find("t")
        if text is None or not text.get("p"):
            continue
        runs = [label_run(root, fonts, run) for run in text.findall("s")]
        # Explicit node display must not trigger automatic token reversal or
        # stacking; explicit stacks retain the source's authored line breaks.
        # The text's alignment is the resolved automatic direction; its
        # justification independently locates the authored baseline at t.p.
        alignment = node.get("LabelDisplay", "Auto")
        automatic_display = alignment not in {
            "Left",
            "Center",
            "Right",
            "Above",
            "Below",
        }
        if automatic_display:
            alignment = label_alignment(text)
        labels[int(atom_id)] = NativeAtomLabel(
            "".join(r[0] for r in runs).strip(),
            label_offset(node, text),
            _coalesced_runs(runs),
            alignment,
            text.get("LabelJustification", "Left"),
            (
                float(text.get("BoundingBox", "").split()[3])
                - float(text.get("BoundingBox", "").split()[1])
            )
            / 2
            if alignment in {"Above", "Below"}
            and len(text.get("BoundingBox", "").split()) == 4
            else None,
            float(text.get("RotationAngle", "0")) / 65536,
            automatic_display=automatic_display,
            marks=_attached_marks(root, node, fonts),
            # Chemvas writes the logical formula and paired baselines,
            # without ChemDraw's LabelAlignment or formula face bits.
            chemvas_formula=(
                root.get("CreationProgram") == "Chemvas"
                and "LabelAlignment" not in text.attrib
                and text.get("Justification") in {"Left", "Right"}
                and text.get("Justification") == text.get("LabelJustification")
                and node.get("NodeType") == "Nickname"
                and automatic_display
                and len(runs) == 1
                and runs[0][3] & 0x60 == 0
            ),
        )
    return labels

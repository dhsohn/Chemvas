"""Leading caption breaks and rotated notes that have no native anchor."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.features.cdxml_new_objects import append_new_objects
from chemvas.ui.export.cdxml_native_text import write_native_caption

CAPTION = """<CDXML CaptionSize="12"><fonttable><font id="3" name="Arial"/></fonttable>
<t id="2" p="1 2"><objecttag Name="keep" Value="v"><s font="3" size="10">inner</s></objecttag>
<annotation id="4"/><s font="3" size="12">old</s></t></CDXML>"""


pytestmark = pytest.mark.usefixtures("qt_application")


def test_caption_keeps_rich_breaks_and_bold():
    root = ET.fromstring(CAPTION)
    node = root.find("t")
    write_native_caption(root, node, {"html": "<b><br/>First<br/><br/>Last</b>"})
    assert "".join(_direct_runs(node)) == "\nFirst\n\nLast"
    assert int(node.find("s").attrib["face"]) & 1


def _direct_runs(node: ET.Element) -> list[str]:
    return [child.text or "" for child in node if child.tag == "s"]


@pytest.mark.parametrize("text", ["\nHello", "\n\nHello", "Hello\nWorld", "\n"])
def test_caption_keeps_leading_breaks_and_nontext_children(text):
    root = ET.fromstring(CAPTION)
    node = root.find("t")
    assert node is not None
    write_native_caption(root, node, {"text": text, "html": ""})
    kept = node.find("objecttag")
    assert kept is not None
    assert kept.get("Name") == "keep"
    assert kept.get("Value") == "v"
    assert kept.find("s") is not None
    assert kept.find("s").text == "inner"
    assert node.find("annotation").get("id") == "4"
    runs = _direct_runs(node)
    assert "".join(runs) == text
    assert runs[0].startswith("\n") == text.startswith("\n")
    assert "old" not in runs


def _append_note(note: dict) -> ET.Element:
    root = ET.fromstring(
        '<CDXML CaptionSize="10"><fonttable><font id="1" name="Arial"/></fonttable>'
        '<page id="1"></page></CDXML>'
    )
    append_new_objects(
        root,
        {
            "cdxml_source": {"offset": [1, 2], "items": {"notes": [None]}},
            "model": {"atoms": {}},
            "notes": [note],
        },
        fresh=lambda: "9",
        color_index=lambda _color: "0",
        note_writer=write_native_caption,
        atom_native={},
    )
    text = root.find(".//t")
    assert text is not None
    return text


def test_new_note_without_rotation_uses_caption_baseline():
    text = _append_note({"text": "Hi", "html": "", "x": 3, "y": 4})
    assert text.get("p") == "4 16"
    assert text.get("RotationAngle") is None
    assert "".join(text.itertext()) == "Hi"


@pytest.mark.parametrize(
    ("rotation", "x_shift", "y_shift"),
    [(90, -10, 0), (180, 0, -10)],
)
def test_new_note_without_native_caption_rotates_baseline(rotation, x_shift, y_shift):
    text = _append_note(
        {"text": "Hi", "html": "", "x": 3, "y": 4, "rotation": rotation}
    )
    px, py = (float(value) for value in text.get("p", "").split())
    assert px == pytest.approx(3 + 1 + x_shift)
    assert py == pytest.approx(4 + 2 + y_shift)
    assert float(text.get("RotationAngle", "0")) == pytest.approx(rotation * 65536)


def test_native_caption_placement_still_adds_rotation():
    text = _append_note(
        {
            "text": "Hi",
            "html": "",
            "x": 3,
            "y": 4,
            "rotation": 90,
            "native_caption": [10, 0, "Center", 15],
        }
    )
    px, py = (float(value) for value in text.get("p", "").split())
    # Clockwise 90° sends a +x offset down the page.
    assert px == pytest.approx(3 + 1)
    assert py == pytest.approx(4 + 2 + 10)
    assert text.get("Justification") == "Center"
    assert float(text.get("RotationAngle", "0")) == pytest.approx(105 * 65536)


@pytest.mark.parametrize(
    "rotation", [450, -630, 360090, -(2**53 - 1), 2**53 - 1, 360 * 2**31]
)
def test_multiple_turns_preserve_caption_direction(rotation):
    note = {"text": "Hi", "x": 3, "y": 4}
    wrapped = _append_note({**note, "rotation": rotation})
    plain = _append_note({**note, "rotation": rotation % 360})
    actual = int(wrapped.get("RotationAngle", "0"))
    assert abs(actual) < 360 * 65536
    assert actual % (360 * 65536) == (rotation % 360) * 65536
    assert list(map(float, wrapped.get("p").split())) == pytest.approx(
        list(map(float, plain.get("p").split()))
    )


def test_native_caption_retains_fractional_rotation_with_large_anchor():
    intrinsic = 2**53 - 1
    text = _append_note(
        {
            "text": "Hi",
            "x": 3,
            "y": 4,
            "rotation": 0.25,
            "native_caption": [10, 0, "Center", intrinsic],
        }
    )
    assert int(text.get("RotationAngle")) == round((intrinsic % 360 + 0.25) * 65536)

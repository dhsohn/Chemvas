"""Native three-stroke arrows in Chemvas route layouts."""

import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

import pytest


def _document(dx, dy):
    root = ET.Element("CDXML")
    page = ET.SubElement(root, "page", Width="842", Height="595")
    group = ET.SubElement(page, "group", id="9")

    def point(x, y):
        return f"{x + dx} {y + dy} 0"

    tip = point(582, 336.5)
    strokes = [
        (point(502, 386.5), tip),
        (point(577.09895788, 344.048495621), tip),
        (tip, point(573.067187726, 337.597663375)),
    ]
    for i, (tail, head) in enumerate(strokes, 10):
        ET.SubElement(
            group, "arrow", id=str(i), Tail3D=tail, Head3D=head, LineWidth="1.5"
        )
    return root


@pytest.fixture
def verify(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "examples"))
    from scheme_guard import _check_native_xml

    def check(before, after, delta=(7, -3), shaft=None):
        if shaft is None:
            shaft = [(81, 89), (161, 39)]
        return _check_native_xml(before, after, [], {}, {}, {}, [], [(shaft, delta)])

    return check


def test_group_translation_preserves_invariants(verify):
    moved = verify(_document(0, 0), _document(7, -3))
    assert moved == verify(_document(0, 0), _document(0, 0), (0, 0))
    assert "Tail3D" not in moved and "Head3D" not in moved
    assert 'LineWidth="1.5"' in moved


@pytest.mark.parametrize("segment", range(3))
@pytest.mark.parametrize("attr", ["Tail3D", "Head3D"])
def test_every_endpoint_must_translate(verify, segment, attr):
    after = _document(7, -3)
    after.find("./page/group")[segment].set(attr, "589 334 0")
    with pytest.raises(ValueError):
        verify(_document(0, 0), after)


@pytest.mark.parametrize(
    "defect", ["missing", "extra", "nested", "detached", "z", "nan"]
)
def test_invalid_geometry_even_when_unchanged(verify, defect):
    root = _document(0, 0)
    group = root.find("./page/group")
    if defect == "missing":
        del group[1].attrib["Head3D"]
    elif defect == "extra":
        group.append(deepcopy(group[2]))
    elif defect == "nested":
        ET.SubElement(group[0], "graphic")
    elif defect == "detached":
        group[1].set("Head3D", "581 336.5 0")
    elif defect == "z":
        group[2].set("Head3D", "573 337 1")
    else:
        group[2].set("Head3D", "nan 337 0")
    with pytest.raises(ValueError):
        verify(root, deepcopy(root), (0, 0))


@pytest.mark.parametrize("defect", ["offset", "wrong_delta", "control", "duplicate"])
def test_group_requires_one_matching_simple_arrow(verify, defect):
    before, after = _document(0, 0), _document(7, -3)
    shaft = [(81, 89), (161, 39)]
    if defect == "offset":
        before, after = _document(1, 0), _document(8, -3)
    elif defect == "wrong_delta":
        after = _document(7, -4)
    elif defect == "control":
        shaft.append((120, 50))
    else:
        for root in (before, after):
            root.find("page").append(deepcopy(root.find("./page/group")))
    with pytest.raises(ValueError):
        verify(before, after, shaft=shaft)


@pytest.mark.parametrize("attr", ["id", "LineWidth", "Z"])
def test_group_keeps_native_markup_in_comparison(verify, attr):
    after = _document(7, -3)
    after.find("./page/group")[1].set(attr, "42")
    with pytest.raises(ValueError, match="Native CDXML changed"):
        verify(_document(0, 0), after)

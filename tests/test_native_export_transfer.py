"""Clipboard round trips from real figure exports and refusal before Cut."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.domain.document import Atom, Bond, validate_clipboard_selection_payload
from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_cdxml_export import _export_cdxml, _simple_state
from tests.test_native_bond_convention import _ring
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_query_transfer import QUERY, _cut_refused
from tests.test_native_structure_clipboard import _open, _paste


def _roundtrip(views, raw):
    source, target = views
    _open(source, raw)
    assert _paste(target, _copy(source))
    state = target.services.canvas_document_session_service.snapshot_state()
    return ET.fromstring(update_native_document(state))


@pytest.mark.parametrize("style", ["double", "benzene", "bold_in", "bold_out"])
def test_exported_bond_metrics_survive_paste(views, style):
    if style == "benzene":
        state = _ring("double")
        for bond in state["model"]["bonds"][2::2]:
            bond.update(order=2, style="double")
    else:
        state = _simple_state(
            atoms={0: Atom("C", 0, 0), 1: Atom("C", 40, 0)},
            bonds=[Bond(0, 1, 2 if style == "double" else 1, style)],
        )
    raw, _ = _export_cdxml(state, target_width_mm=125)
    name = "BoldWidth" if style.startswith("bold") else "BondSpacing"

    def values(root):
        return sorted(float(b.attrib[name]) for b in root.iter("b") if name in b.attrib)

    expected = values(ET.fromstring(raw))
    assert len(expected) == (3 if style == "benzene" else 1)
    assert values(_roundtrip(views, raw)) == pytest.approx(expected)


@pytest.mark.parametrize("label", ["Cl", "Br", "Me", "Ph"])
def test_exported_trailing_label_survives_paste_and_recopy(views, label):
    state = _simple_state(
        atoms={0: Atom(label, 0, 0, explicit_label=True), 1: Atom("C", 40, 0)}
    )
    raw, _ = _export_cdxml(state)
    text = ET.fromstring(raw).find(".//n/t")
    assert text.get("Justification") == text.get("LabelJustification") == "Right"
    restored = _roundtrip(views, raw).find(".//n/t")
    assert (
        restored.get("LabelAlignment") == restored.get("LabelJustification") == "Right"
    )
    assert restored.find("s").text == label
    if ET.fromstring(raw).get("LabelSize") is None:
        assert float(restored.find("s").get("size")) == float(
            text.find("s").get("size")
        )
    assert any(
        attrs.get("trailing_label")
        for attrs in _copy(views[1])["native_structure"]["atom_attributes"].values()
    )


@pytest.mark.parametrize(
    "tag,name,value",
    [
        ("t", "RotationAngle", "90"),
        ("t", "Justification", "Right"),
        ("t", "Justification", "Center"),
        ("s", "Visible", "no"),
        ("s", "size", "nan"),
        ("s", "face", "1"),
        ("s", "font", "9"),
        ("s", "color", "2"),
    ],
)
def test_unsupported_label_format_refuses_cut(views, tag, name, value):
    root = ET.fromstring(QUERY)
    root.find(f".//{tag}").set(name, value)
    _open(views[0], ET.tostring(root))
    _cut_refused(views[0], name)


@pytest.mark.parametrize(
    "metric", ["BoldWidth", "BondSpacing", "BondSpacingAbs", "LineWidth", "HashSpacing"]
)
@pytest.mark.parametrize("invalid", [0, -1, float("nan"), float("inf"), True, "2"])
def test_untrusted_metrics_rejected(views, metric, invalid):
    _open(views[0], QUERY)
    payload = _copy(views[0])
    payload["native_structure"]["bond_attributes"] = {"0:1": {metric: invalid}}
    assert not validate_clipboard_selection_payload(payload)


def test_exported_label_with_document_defaults(views):
    state = _simple_state(atoms={0: Atom("Cl", 0, 0), 1: Atom("C", 40, 0)})
    raw, _ = _export_cdxml(state)
    root = ET.fromstring(raw)
    run = root.find(".//n/t/s")
    root.set("LabelSize", "12")
    run.set("size", "12")
    _open(views[1], QUERY)
    restored = _roundtrip(views, ET.tostring(root))
    assert restored.find(".//n/t/s[.='Cl']").get("size") == "12.0"
    assert any(
        record.get("label_size") == 12
        for record in _copy(views[1])["native_structure"]["atom_attributes"].values()
    )


def test_explicit_run_in_different_document_defaults(views):
    from tests.test_native_clipboard_attributes import _carbon_bond

    raw = _carbon_bond("NH2", "7", "2").replace(b"<s>", b'<s size="10" face="0">')
    target = ET.fromstring(QUERY)
    target.set("LabelSize", "12")
    _open(views[1], ET.tostring(target))
    restored = _roundtrip(views, raw)
    run = restored.find(".//n/t/s[.='NH2']")
    assert float(run.get("size")) == 10
    assert run.get("face") == "0"
    assert any(
        attrs.get("plain_label")
        for attrs in _copy(views[1])["native_structure"]["atom_attributes"].values()
    )


def test_recopy_from_exported_font_table(views):
    state = _simple_state(atoms={0: Atom("Cl", 0, 0), 1: Atom("C", 40, 0)})
    raw, _ = _export_cdxml(state)
    target = ET.fromstring(raw)
    page = target.find("page")
    for child in list(page):
        page.remove(child)
    _open(views[1], ET.tostring(target))
    restored = _roundtrip(views, raw)
    assert restored.find(".//n/t/s").get("font") == "0"
    assert _copy(views[1])["native_structure"]

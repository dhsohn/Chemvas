from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from copy import deepcopy
from typing import TYPE_CHECKING

import pytest

from chemvas.bootstrap import document_patch as cli
from chemvas.domain.document.inspection import (
    component_inventory,
    inspect_component_inventory,
)
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.document_patch import inspect_document_graph

if TYPE_CHECKING:
    from pathlib import Path


def _external(charge: str, *, note: bool = False) -> bytes:
    caption = '<t id="30" p="20 100"><s>original</s></t>' if note else ""
    return (
        '<CDXML><page BoundingBox="0 0 200 200"><fragment id="10">'
        f'<n id="20" p="50 50" Element="7" Charge="{charge}"/>'
        f"</fragment>{caption}</page></CDXML>"
    ).encode()


@pytest.mark.parametrize("charge", [-2, -1, 0, 1, 2])
def test_native_charge_inspection_is_detached_and_repeatable(charge: int) -> None:
    state = parse_cdxml_document(_external(str(charge))).state
    before = deepcopy(state)
    inventory = inspect_component_inventory(state)
    assert inventory.components[0].formal_charge == charge
    assert inventory.model.atom_annotations[0] == {"formal_charge": charge}
    assert (
        component_inventory(state, inventory.model).components == inventory.components
    )
    assert inspect_document_graph(state)["atoms"][0]["annotation"] == {
        "formal_charge": charge
    }
    assert state == before
    assert state["marks"] == []


def test_invalid_native_charge_does_not_report_zero() -> None:
    state = parse_cdxml_document(_external("invalid")).state
    with pytest.raises(ValueError):
        inspect_document_graph(state)


@pytest.mark.parametrize("kind", ["plus", "radical", "minus"])
def test_native_charge_does_not_double_count_or_hide_conflicting_marks(
    kind: str,
) -> None:
    state = parse_cdxml_document(_external("1")).state
    state["marks"] = [{"atom_id": 0, "kind": kind}]
    if kind == "minus":
        with pytest.raises(ValueError, match="Conflicting native charge"):
            inspect_document_graph(state)
    else:
        component = inspect_document_graph(state)["components"][0]
        assert component["formal_charge"] == 1
        assert component["radical_electrons"] == int(kind == "radical")


def test_deleted_native_atom_does_not_contribute_charge() -> None:
    state = parse_cdxml_document(_external("1")).state
    state["model"]["atoms"] = {}
    assert inspect_document_graph(state)["components"] == []


@pytest.mark.parametrize("note", [False, True])
@pytest.mark.usefixtures("qt_application")
def test_external_note_patch_roundtrip_preserves_charge_and_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], note: bool
) -> None:
    source = tmp_path / "external.cdxml"
    raw = _external("-1", note=note)
    source.write_bytes(raw)
    before_stat = source.stat()
    assert cli.run(["inspect-document", str(source)]) == 0
    inspected = json.loads(capsys.readouterr().out)
    assert inspected["components"][0]["formal_charge"] == -1
    patch = tmp_path / "patch.json"
    patch.write_text(
        json.dumps(
            {
                "format": "chemvas-graph-patch",
                "version": 1,
                "source_sha256": inspected["source_sha256"],
                "operations": [
                    {
                        "op": "add_note",
                        "note_index": int(note) + i,
                        "note": {"text": text, "x": 10 + i * 20, "y": 20},
                    }
                    for i, text in enumerate(["memo", "second"])
                ],
            }
        )
    )
    assert cli.run(["apply-patch", str(source), str(patch), "--dry-run"]) == 0
    dry = json.loads(capsys.readouterr().out)
    output = tmp_path / "patched.cdxml"
    assert (
        cli.run(["apply-patch", str(source), str(patch), "--output", str(output)]) == 0
    )
    saved = json.loads(capsys.readouterr().out)
    assert dry["candidate_sha256"] == saved["candidate_sha256"]
    assert saved["candidate_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert source.read_bytes() == raw
    assert source.stat().st_mtime_ns == before_stat.st_mtime_ns
    root = ET.fromstring(output.read_bytes())
    original_node = ET.fromstring(raw).find(".//n")
    # The canonical save assigns Z; native chemistry and coordinates are exact.
    assert {
        key: value for key, value in root.find(".//n").attrib.items() if key != "Z"
    } == original_node.attrib
    z = [int(e.attrib["Z"]) for e in root.iter() if e.tag in {"n", "t"}]
    assert len(z) == len(set(z)) and min(z) > 0
    assert len(root.findall(".//n")) == 1
    assert len(root.findall(".//graphic")) == 0
    # Check both snapshot reopening and a consumer that reads native XML only.
    native = ET.tostring(root)
    for content in (output.read_bytes(), native):
        state = parse_cdxml_document(content).state
        report = inspect_document_graph(state)
        assert report["components"][0]["formal_charge"] == -1
        assert report["note_count"] == int(note) + 2
        assert [n["text"] for n in report["notes"]][-2:] == ["memo", "second"]


_CO_NATIVE = (
    b'<CDXML LabelFont="3" LabelSize="10" BondLength="20">'
    b'<fonttable><font id="3" name="Arial"/></fonttable>'
    b'<page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
    b'<n id="3" p="50 50"/><n id="4" p="70 50" Element="8">'
    b'<t p="70 50"><s font="3" size="10" face="96">O</s></t></n>'
    b'<b id="5" B="3" E="4"/></fragment></page></CDXML>'
)


def _sha_patch(source_bytes: bytes, operations: list[dict[str, object]]) -> str:
    return json.dumps(
        {
            "format": "chemvas-graph-patch",
            "version": 1,
            "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "operations": operations,
        }
    )


@pytest.mark.usefixtures("qt_application")
def test_apply_patch_short_hex_atom_color_on_native_document(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "native.cdxml"
    source.write_bytes(_CO_NATIVE)
    patch = tmp_path / "patch.json"
    patch.write_text(
        _sha_patch(
            _CO_NATIVE,
            [{"op": "update_atom", "atom_id": 0, "changes": {"color": "#f00"}}],
        )
    )
    output = tmp_path / "colored.cdxml"
    assert (
        cli.run(["apply-patch", str(source), str(patch), "--output", str(output)]) == 0
    )
    capsys.readouterr()
    assert output.is_file()
    native = output.read_bytes()
    marker = b"\n<!-- ChemvasDocument:"
    assert marker in native
    root = ET.fromstring(native[: native.index(marker)])
    color_index = root.find('.//n[@id="3"]').get("color")
    assert color_index is not None
    entry = root.find("colortable")[int(color_index) - 2]
    assert (
        round(float(entry.get("r")) * 255),
        round(float(entry.get("g")) * 255),
        round(float(entry.get("b")) * 255),
    ) == (255, 0, 0)
    reopened = parse_cdxml_document(native[: native.index(marker)])
    atoms = reopened.state["model"]["atoms"]
    color = atoms[0]["color"] if 0 in atoms else atoms["0"]["color"]
    assert color == "#ff0000"


@pytest.mark.parametrize("symbol", ["Ac", "Ts", "Ar"])
@pytest.mark.usefixtures("qt_application")
def test_apply_patch_refuses_ambiguous_native_element_labels(
    tmp_path: Path, symbol: str, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "native.cdxml"
    source.write_bytes(_CO_NATIVE)
    patch = tmp_path / "patch.json"
    patch.write_text(
        _sha_patch(
            _CO_NATIVE,
            [{"op": "update_atom", "atom_id": 0, "changes": {"element": symbol}}],
        )
    )
    output = tmp_path / "rejected.cdxml"
    with pytest.raises(SystemExit) as error:
        cli.run(["apply-patch", str(source), str(patch), "--output", str(output)])
    assert error.value.code == 2
    assert "elemental label" in capsys.readouterr().err
    assert not output.exists()
    assert source.read_bytes() == _CO_NATIVE


@pytest.mark.usefixtures("qt_application")
@pytest.mark.parametrize(("rotation", "native_degrees"), [(-32.7, -32.7), (360090, 90)])
def test_external_patch_survives_without_embedded_snapshot(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    rotation: float,
    native_degrees: float,
) -> None:
    from chemvas.ui.canvas.native_document_layout import native_caption_layouts
    from tests.test_cdxml_charge_annotations import charge_document

    raw = charge_document().replace(
        b"</page>",
        b'<t id="41" p="20 100"><s>Title</s>'
        b'<objecttag id="42" Name="caption" Value="v"/></t></page>',
    )
    source = tmp_path / "external.cdxml"
    source.write_bytes(raw)
    patch = tmp_path / "patch.json"
    output = tmp_path / "patched.cdxml"
    operations = [
        {"op": "move_atom", "atom_id": 0, "x": -125.59, "y": -60.89},
        {"op": "move_atom", "atom_id": 0, "x": -100.59, "y": -80.89},
        {"op": "update_note", "note_index": 0, "content": {"text": "\n\nTitle 2\n"}},
        {
            "op": "add_note",
            "note_index": 1,
            "note": {"x": 10, "y": 20, "text": "\nRotate", "rotation": rotation},
        },
    ]
    patch.write_text(_sha_patch(raw, operations))
    args = ["apply-patch", str(source), str(patch)]
    assert cli.run([*args, "--dry-run"]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert cli.run([*args, "--output", str(output)]) == 0
    saved = output.read_bytes()
    assert hashlib.sha256(saved).hexdigest() == dry["candidate_sha256"]
    assert source.read_bytes() == raw
    root = ET.fromstring(saved)
    assert root.find('.//t[@id="41"]/objecttag[@Value="v"]') is not None
    graphic = root.find('.//graphic[@id="36"]')
    assert graphic.find('represent[@object="27"]') is not None
    assert list(map(float, graphic.attrib["BoundingBox"].split())) == pytest.approx(
        [99.39, 78.5, 91.89, 78.5]
    )
    assert int(root.findall("./page/t")[-1].attrib["RotationAngle"]) == round(
        native_degrees * 65536
    )
    native = parse_cdxml_document(ET.tostring(root)).state
    embedded = parse_cdxml_document(saved).state
    for state in (native, embedded):
        assert [note["text"] for note in state["notes"]] == [
            "\n\nTitle 2\n",
            "\nRotate",
        ]
        assert inspect_document_graph(state)["components"][0]["formal_charge"] == 1
    assert embedded["notes"][1]["rotation"] == rotation
    assert native_caption_layouts(native)[1][3] == pytest.approx(
        native_degrees, abs=1 / 65536
    )

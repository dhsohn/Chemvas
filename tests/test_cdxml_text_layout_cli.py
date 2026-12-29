"""Synthetic consumer metrics through the real public rendering command.

These fixtures test the explicit measurement contract, not native font rendering.
"""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from copy import deepcopy

import pytest

from chemvas.bootstrap import document_render as cli
from chemvas.domain.document import (
    CANVAS_FILE_VERSION,
    Atom,
    Bond,
    MoleculeModel,
    serialize_model_state,
    serialize_settings,
)
from chemvas.features.export.cdxml_consumer_validation import validate_consumer_objects
from tests.document_file_helpers import write_document, write_payload_text

pytestmark = pytest.mark.usefixtures("qt_application")


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _render(source, output, sidecar=None, *, width=170):
    args = [
        "render-document",
        str(source),
        "--output",
        str(output),
        "--width-mm",
        str(width),
    ]
    if sidecar is not None:
        args += ["--cdxml-layout-reference", str(sidecar)]
    return cli.run(args)


def _fixture(tmp_path, capsys, *, rotated=False, angle=-90):
    source = tmp_path / "source.cdxml"
    notes = [
        {"text": "A_A\n-1.0", "x": 20, "y": 20},
        {"text": "A_B\n-2.0", "x": 65, "y": 20},
        {"text": "anchor", "x": 250, "y": 180},
    ]
    if rotated:
        notes = [
            {"text": "rotated note", "x": 20, "y": 90, "rotation": angle},
            {"text": "anchor", "x": 250, "y": 180},
        ]
    state = {
        "model": serialize_model_state(
            MoleculeModel(
                atoms={
                    0: Atom("O", 20, 130, explicit_label=True),
                    1: Atom("C", 50, 130, explicit_label=True),
                },
                bonds=[Bond(0, 1)],
            )
        ),
        "notes": notes,
        "ring_fills": [],
        "marks": [],
        "arrows": [{"kind": "line", "start": [20, 150], "end": [50, 150]}],
        "ts_brackets": [],
        "shapes": [],
        "orbitals": [],
        "settings": serialize_settings(
            bond_length_px=20.0,
            arrow_line_width=1.5,
            arrow_head_scale=0.4,
            orbital_phase_enabled=True,
            text_font_size=12,
            text_font_weight=400,
            text_italic=False,
            sheet_size="A4",
            sheet_orientation="portrait",
        ),
        "last_smiles_input": None,
    }
    write_document(source, state, CANVAS_FILE_VERSION)
    producer = tmp_path / "before.cdxml"
    assert _render(source, producer, width=40 if rotated else 170) == 0
    capsys.readouterr()
    root = ET.fromstring(producer.read_bytes())
    native = deepcopy(root)
    texts = native.findall("./page/t")
    for t in texts:
        x, y = map(float, t.get("p").split())
        t.set("BoundingBox", f"{x} {y - 10} {x + 20} {y + 2}")
    if rotated:
        page = root.find("page")
        texts[0].set("BoundingBox", f"5 -6 20 {float(page.get('Height')) - 20}")
    else:
        second_x = float(texts[2].get("p").split()[0])
        x, y = map(float, texts[0].get("p").split())
        texts[0].set("BoundingBox", f"{x} {y - 10} {second_x + 2} {y + 2}")
    consumer = tmp_path / "consumer.cdxml"
    consumer.write_bytes(ET.tostring(native))
    payload = dict(
        version=2,
        producer_sha256=_hash(producer.read_bytes()),
        export_options={
            "format": "cdxml",
            "scope": "sheet",
            "sizing": "bond",
            "background": "white",
            "dpi": 300,
            "width_mm": 40 if rotated else 170,
            "max_height_mm": None,
            "min_font_pt": None,
        },
        label_bindings_sha256=None,
        producer_frame=list(map(float, root.find("page").get("BoundingBox").split())),
        consumer_frame=list(map(float, native.find("page").get("BoundingBox").split())),
        font_mapping={
            f.get("name"): f.get("name") for f in root.findall("./fonttable/font")
        },
        consumer_environment={
            "creation_program": "Chemvas",
            "platform": "synthetic test",
            "executable_sha256": "1" * 64,
        },
        source_sha256=_hash(source.read_bytes()),
        consumer_sha256=_hash(consumer.read_bytes()),
        consumer_file=consumer.name,
        notes=[0] if rotated else [0, 1],
    )
    sidecar = tmp_path / "layout.json"
    write_payload_text(sidecar, json.dumps(payload))
    return source, producer, consumer, sidecar, payload


def _save_consumer(consumer, root, sidecar, payload):
    consumer.write_bytes(ET.tostring(root))
    payload["consumer_sha256"] = _hash(consumer.read_bytes())
    write_payload_text(sidecar, json.dumps(payload))


def test_caption_and_value_move_together_preserving_fixed_page_and_text(
    tmp_path, capsys
):
    source, before, consumer, sidecar, _ = _fixture(tmp_path, capsys)
    source_bytes = source.read_bytes()
    native_bytes = consumer.read_bytes()
    output = tmp_path / "after.cdxml"
    assert _render(source, output, sidecar) == 0
    report = json.loads(capsys.readouterr().out)
    original = ET.fromstring(before.read_bytes())
    corrected = ET.fromstring(output.read_bytes())
    a, b = original.findall("./page/t"), corrected.findall("./page/t")
    shifts = []
    for index, (left, right) in enumerate(zip(a, b, strict=True)):
        xy_a, xy_b = [list(map(float, t.get("p").split())) for t in (left, right)]
        if index in (2, 3):
            shifts.append(xy_b[0] - xy_a[0])
            assert xy_b[1] == xy_a[1]
            right.set("p", left.get("p"))
        assert ET.tostring(left) == ET.tostring(right)
    assert shifts[0] > 2
    assert shifts[0] == pytest.approx(shifts[1])
    assert ET.tostring(original) == ET.tostring(corrected)
    assert report["width_points"] == pytest.approx(170 * 72 / 25.4)
    assert report["cdxml_layout_reference"]["consumer_sha256"] == _hash(native_bytes)
    assert source.read_bytes() == source_bytes
    assert consumer.read_bytes() == native_bytes
    repeated = tmp_path / "default-again.cdxml"
    assert _render(source, repeated) == 0
    assert repeated.read_bytes() == before.read_bytes()


def test_rotated_note_uses_existing_page_margin_without_resizing(tmp_path, capsys):
    source, before, _, sidecar, _ = _fixture(tmp_path, capsys, rotated=True)
    output = tmp_path / "after.cdxml"
    assert _render(source, output, sidecar, width=40) == 0
    original = ET.fromstring(before.read_bytes())
    corrected = ET.fromstring(output.read_bytes())
    a, b = original.find("./page/t"), corrected.find("./page/t")
    ax, ay = map(float, a.get("p").split())
    bx, by = map(float, b.get("p").split())
    assert bx == ax
    assert by - ay == pytest.approx(6 + 72 / 25.4 + 0.02)
    b.set("p", a.get("p"))
    assert ET.tostring(original) == ET.tostring(corrected)


_LAYOUT_CHANGES = {
    "page_linewidth": ("page", "LineWidth", "5", "stroke size"),
    "fragment_linewidth": (".//fragment", "LineWidth", "5", "stroke size"),
    "bond_linewidth": (".//b", "LineWidth", "5", "stroke size"),
    "bond_bold": (".//b", "BoldWidth", "32", "stroke size"),
    "bond_margin": (".//b", "MarginWidth", "12", "stroke size"),
    "page_visible": ("page", "Visible", "no", "visibility"),
    "caption_visible": ("./page/t", "Visible", "no", "visibility"),
    "object_visible": (".//n", "Visible", "no", "visibility"),
    "text_lineheight": ("./page/t", "LineHeight", "15", "line spacing"),
    "inherited_height": ("page", "LineHeight", "15", "line spacing"),
    "caption_lineheight": ("./page/t", "CaptionLineHeight", "15", "line spacing"),
}


def _change_reference_object(change, root):
    if change in _LAYOUT_CHANGES:
        selector, attribute, value, _ = _LAYOUT_CHANGES[change]
        root.find(selector).set(attribute, value)
    elif change == "page_background":
        root.find("page").set("bgcolor", "0")
    elif change in {"curve", "embeddedobject"}:
        extra = ET.SubElement(root.find("page"), change, id="90001")
        if change == "curve":
            extra.set("CurvePoints", "0 0 1 2 3 4 5 6")
            extra.set("ArrowheadHead", "Full")
    elif change in {"Topology", "Rxn", "BondQuery"}:
        root.find(".//b").set(change, "1")
    elif change in {"EnhancedStereoGroup", "EnhancedStereoType", "ElementList"}:
        root.find(".//n").set(change, "1")
    else:
        return False
    return True


def _mutate_review_case(change, root, text, payload):
    if change == "producer_hash":
        payload["producer_sha256"] = "0" * 64
    elif change == "export_options":
        payload["export_options"]["width_mm"] = 160
    elif change == "oversized_dpi":
        payload["export_options"]["dpi"] = 10**400
    elif change == "oversized_frame":
        payload["producer_frame"][2] = 10**400
    elif change == "label_hash":
        payload["label_bindings_sha256"] = "0" * 64
    elif change == "producer_frame":
        payload["producer_frame"][2] = 1
    elif change == "consumer_frame":
        root.find("page").set("BoundingBox", "0 0 1 1")
    elif change == "consumer_frame_rebound":
        root.find("page").set("BoundingBox", "0 0 1 1")
        payload["consumer_frame"] = [0, 0, 1, 1]
    elif change == "font_name":
        root.find("./fonttable/font").set("name", "Different Font")
    elif change == "font_id":
        text.find("s").set("font", "9999")
    elif change == "justify":
        text.set("Justification", "Right")
    elif change in {"caption_root", "caption_page", "caption_text"}:
        owner = {
            "caption_root": root,
            "caption_page": root.find("page"),
            "caption_text": text,
        }[change]
        owner.set("CaptionJustification", "Right")
    elif change in {"label_root", "label_page", "label_text"}:
        # Exercise inherited alignment, rather than an unchanged explicit override.
        if change != "label_text":
            for label in root.findall(".//n/t"):
                label.attrib.pop("LabelJustification", None)
        owner = {
            "label_root": root,
            "label_page": root.find("page"),
            "label_text": root.find(".//n/t"),
        }[change]
        owner.set("LabelJustification", "Right")
    elif change == "added_hydrogens":
        node = root.find(".//n")
        assert "NumHydrogens" not in node.attrib
        node.set("NumHydrogens", "9")
    elif _change_reference_object(change, root):
        pass
    elif change == "arrowhead":
        root.find(".//arrow").set("ArrowheadHead", "Full")
    elif change == "node_element":
        root.find(".//n").set("Element", "18")
    elif change == "node_position":
        root.find(".//n").set("p", "0 0")
    elif change == "bond_endpoint":
        root.find(".//b").set("E", "9999")
    elif change == "bond_order":
        root.find(".//b").set("Order", "2")
    elif change == "atom_label":
        root.find(".//n/t/s").text = "altered"
    elif change == "stroke_defaults":
        root.set("LineWidth", "9")
    elif change == "text_interpretation":
        text.set("InterpretChemically", "yes")
    elif change == "environment":
        root.set("CreationProgram", "Another consumer")
    else:
        return False
    return True


@pytest.mark.parametrize(
    "change,match",
    [
        ("source_hash", "source document"),
        ("consumer_hash", "consumer file"),
        ("extra_key", "invalid fields"),
        ("note_missing", "missing or hidden"),
        ("note_bool", "distinct note indices"),
        ("note_duplicate", "distinct note indices"),
        ("text", "changed caption text"),
        ("size", "size or face"),
        ("position", "changed caption position"),
        ("rotation", "changed caption rotation"),
        ("wrap", "rewrapped"),
        ("duplicate_id", "duplicate"),
        ("too_wide", "cannot fit"),
        ("nan_box", "finite"),
        ("unselected_collision", "different note selection"),
        ("producer_hash", "uncorrected producer"),
        ("export_options", "export options"),
        ("oversized_dpi", "export options"),
        ("oversized_frame", "four finite numbers"),
        ("label_hash", "label bindings"),
        ("producer_frame", "producer frame"),
        ("consumer_frame", "consumer frame"),
        ("consumer_frame_rebound", "cannot fit"),
        ("font_name", "expected font mapping"),
        ("font_id", "undefined font ID"),
        ("justify", "justification"),
        ("caption_root", "justification"),
        ("caption_page", "justification"),
        ("caption_text", "justification"),
        ("label_root", "justification"),
        ("label_page", "justification"),
        ("label_text", "justification"),
        ("added_hydrogens", "hydrogen count"),
        ("page_background", "page color"),
        ("curve", "object inventory"),
        ("embeddedobject", "object inventory"),
        ("Topology", "semantics or topology"),
        ("Rxn", "semantics or topology"),
        ("BondQuery", "semantics or topology"),
        ("EnhancedStereoGroup", "semantics or topology"),
        ("EnhancedStereoType", "semantics or topology"),
        ("ElementList", "semantics or topology"),
        ("arrowhead", "arrow semantics"),
        ("node_element", "semantics or topology"),
        ("node_position", "n geometry"),
        ("bond_endpoint", "semantics or topology"),
        ("bond_order", "semantics or topology"),
        ("atom_label", "caption text"),
        ("environment", "consumer environment"),
        ("stroke_defaults", "drawing scale or stroke defaults"),
        ("text_interpretation", "text interpretation"),
        *((name, case[-1]) for name, case in _LAYOUT_CHANGES.items()),
    ],
)
def test_invalid_measurement_refuses_without_writing(tmp_path, capsys, change, match):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    text = root.find("./page/t")
    if _mutate_review_case(change, root, text, payload):
        pass
    elif change == "source_hash":
        payload["source_sha256"] = "0" * 64
    elif change == "extra_key":
        payload["unknown"] = 1
    elif change == "note_missing":
        payload["notes"] = [9]
    elif change == "note_bool":
        payload["notes"] = [True]
    elif change == "note_duplicate":
        payload["notes"] = [0, 0]
    elif change == "unselected_collision":
        payload["notes"] = [0]
    elif change == "text":
        text.find("s").text = "changed"
    elif change == "size":
        text.find("s").set("size", "100")
    elif change == "position":
        text.set("p", "10 10")
    elif change == "rotation":
        text.set("RotationAngle", "65536")
    elif change == "wrap":
        text.set("LineStarts", "2")
    elif change == "duplicate_id":
        root.find("page").append(deepcopy(text))
    elif change == "too_wide":
        text.set("BoundingBox", "0 0 10000 30")
    elif change == "nan_box":
        text.set("BoundingBox", "NaN 0 20 30")
    consumer.write_bytes(ET.tostring(root))
    payload["consumer_sha256"] = _hash(consumer.read_bytes())
    if change == "consumer_hash":
        payload["consumer_sha256"] = "0" * 64
    write_payload_text(sidecar, json.dumps(payload))
    output = tmp_path / "after.cdxml"
    source_bytes = source.read_bytes()
    with pytest.raises(SystemExit) as error:
        _render(source, output, sidecar)
    assert error.value.code == 2
    assert match in capsys.readouterr().err
    assert not output.exists()
    assert source.read_bytes() == source_bytes


@pytest.mark.parametrize(
    "field,index,number,match",
    [
        ("export_options", "dpi", "300.00000000000000001", "export options"),
        ("producer_frame", 0, "1e-400", "start at zero"),
        ("consumer_frame", 1, "-1e-400", "start at zero"),
    ],
)
def test_reference_rejects_mismatches_before_float_rounding(
    tmp_path, capsys, field, index, number, match
):
    source, _, _, sidecar, payload = _fixture(tmp_path, capsys)
    payload[field][index] = "RAW_NUMBER"
    write_payload_text(sidecar, json.dumps(payload).replace('"RAW_NUMBER"', number))
    output = tmp_path / "after.cdxml"
    with pytest.raises(SystemExit) as error:
        _render(source, output, sidecar)
    assert error.value.code == 2
    assert match in capsys.readouterr().err
    assert not output.exists()


def test_reference_rejects_other_formats_and_existing_destination(tmp_path, capsys):
    source, _, _, sidecar, _ = _fixture(tmp_path, capsys)
    output = tmp_path / "after.svg"
    with pytest.raises(SystemExit):
        _render(source, output, sidecar)
    assert "CDXML output only" in capsys.readouterr().err
    assert not output.exists()
    output = tmp_path / "after.cdxml"
    output.write_bytes(b"keep existing")
    with pytest.raises(SystemExit):
        _render(source, output, sidecar)
    assert "already exists" in capsys.readouterr().err
    assert output.read_bytes() == b"keep existing"


def test_post_collision_margin_refuses_even_when_box_is_inside_page(tmp_path, capsys):
    source, before, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    first = tmp_path / "first.cdxml"
    assert _render(source, first, sidecar) == 0
    original = ET.fromstring(before.read_bytes()).findall("./page/t")
    corrected = ET.fromstring(first.read_bytes()).findall("./page/t")
    shift = float(corrected[2].get("p").split()[0]) - float(
        original[2].get("p").split()[0]
    )
    root = ET.fromstring(consumer.read_bytes())
    texts = root.findall("./page/t")
    first_box = list(map(float, texts[0].get("BoundingBox").split()))
    second_box = list(map(float, texts[2].get("BoundingBox").split()))
    width = payload["producer_frame"][2]
    # Increase the left caption so restoring its source gap would leave the
    # right caption only 0.01 pt inside the page. Both boxes fit before reflow.
    first_box[2] += width - 0.01 - (second_box[2] + shift)
    texts[0].set("BoundingBox", " ".join(map(str, first_box)))
    consumer.write_bytes(ET.tostring(root))
    payload["consumer_sha256"] = _hash(consumer.read_bytes())
    write_payload_text(sidecar, json.dumps(payload))
    capsys.readouterr()
    output = tmp_path / "too-tight.cdxml"
    with pytest.raises(SystemExit):
        _render(source, output, sidecar)
    assert "cannot fit the fixed page" in capsys.readouterr().err
    assert not output.exists()


def test_explicit_substitution_is_reported_and_never_claimed_as_font_identity(
    tmp_path, capsys
):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    for font in root.findall("./fonttable/font"):
        old = font.get("name")
        font.set("name", "Declared substitute")
        payload["font_mapping"][old] = "Declared substitute"
    consumer.write_bytes(ET.tostring(root))
    payload["consumer_sha256"] = _hash(consumer.read_bytes())
    write_payload_text(sidecar, json.dumps(payload))
    assert _render(source, tmp_path / "after.cdxml", sidecar) == 0
    report = json.loads(capsys.readouterr().out)["cdxml_layout_reference"]
    assert report["experimental"] is True
    assert report["font_substitution_declared"] is True
    assert report["environment_runtime_verified"] is False


def test_color_table_keeps_eight_bit_channels_without_decimal_truncation():
    from chemvas.ui.export.export_cdxml import _ColorTable

    table = _ColorTable()
    for channel in range(256):
        table.index_for(f"#{channel:02x}{channel:02x}{channel:02x}")
    for channel, color in enumerate(table.to_element()):
        for component in ("r", "g", "b"):
            value = float(color.get(component))
            assert value == channel / 255.0
            assert round(value * 255) == channel


def test_native_dropped_atom_label_ids_preserve_each_label(tmp_path, capsys):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    labels = root.findall(".//n/t")
    assert len(labels) == 2
    for label in labels:
        label.attrib.pop("id")
    consumer.write_bytes(ET.tostring(root))
    payload["consumer_sha256"] = _hash(consumer.read_bytes())
    write_payload_text(sidecar, json.dumps(payload))
    assert _render(source, tmp_path / "accepted.cdxml", sidecar) == 0
    capsys.readouterr()
    labels[0].find("s").text = "N"
    consumer.write_bytes(ET.tostring(root))
    payload["consumer_sha256"] = _hash(consumer.read_bytes())
    write_payload_text(sidecar, json.dumps(payload))
    output = tmp_path / "rejected.cdxml"
    with pytest.raises(SystemExit) as error:
        _render(source, output, sidecar)
    assert error.value.code == 2
    assert not output.exists()
    assert "changed caption text" in capsys.readouterr().err


@pytest.mark.parametrize("kind", ["caption", "label"])
@pytest.mark.parametrize("scope", ["root", "page", "text"])
def test_specific_justification_overrides_legacy_at_each_scope(
    tmp_path, capsys, kind, scope
):
    _, producer, _, _, _ = _fixture(tmp_path, capsys)
    original = ET.fromstring(producer.read_bytes())
    key = "CaptionJustification" if kind == "caption" else "LabelJustification"
    selector = "./page/t" if kind == "caption" else ".//n/t"
    for text in original.findall(selector):
        text.attrib.pop(key, None)
    reference = deepcopy(original)
    original.set(key, "Left")
    target = reference.find(selector)
    owner = {"root": reference, "page": reference.find("page"), "text": target}[scope]
    # Apply the same effective alignment to all text of this category.
    reference.set(key, "Left")
    owner.set(key, "Left")
    target.set("Justification", "Right")
    fonts = {f.get("name"): f.get("name") for f in original.findall("./fonttable/font")}
    validate_consumer_objects(original, reference, fonts)
    owner.set(key, "Right")
    with pytest.raises(ValueError, match="changed text justification"):
        validate_consumer_objects(original, reference, fonts)


def test_removed_explicit_hydrogen_count_is_rejected(tmp_path, capsys):
    _, producer, _, _, _ = _fixture(tmp_path, capsys)
    original = ET.fromstring(producer.read_bytes())
    original.find(".//n").set("NumHydrogens", "3")
    reference = deepcopy(original)
    reference.find(".//n").attrib.pop("NumHydrogens")
    fonts = {f.get("name"): f.get("name") for f in original.findall("./fonttable/font")}
    with pytest.raises(ValueError, match="changed hydrogen count"):
        validate_consumer_objects(original, reference, fonts)


def test_equivalent_layout_overrides_are_accepted(tmp_path, capsys):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    root.find("page").set("Visible", "yes")
    root.find(".//b").set("LineWidth", str(float(root.get("LineWidth")) + 0.001))
    consumer.write_bytes(ET.tostring(root))
    payload["consumer_sha256"] = _hash(consumer.read_bytes())
    write_payload_text(sidecar, json.dumps(payload))
    assert _render(source, tmp_path / "accepted.cdxml", sidecar) == 0


@pytest.mark.parametrize(
    ("box", "reason"),
    [
        ("150 20 165 48", "displaced"),
        # The pen is within one em of the measured ink but reflow moves it past x=0.
        ("15 20 121 48", "outside the fixed page"),
    ],
)
def test_displaced_rotated_box_is_rejected_without_output(
    tmp_path, capsys, box, reason
):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys, rotated=True)
    root = ET.fromstring(consumer.read_bytes())
    root.find("./page/t").set("BoundingBox", box)
    _save_consumer(consumer, root, sidecar, payload)
    output = tmp_path / "displaced.cdxml"
    source_bytes = source.read_bytes()
    with pytest.raises(SystemExit) as error:
        _render(source, output, sidecar, width=40)
    assert error.value.code == 2
    assert reason in capsys.readouterr().err
    assert not output.exists()
    assert source.read_bytes() == source_bytes


def _box_span(text):
    left, top, right, bottom = map(float, text.get("BoundingBox").split())
    return right - left, bottom - top


@pytest.mark.parametrize(
    ("owner", "value"),
    [
        ("text", "1"),
        ("page", "1"),
        ("CDXML", "1"),
        ("text", "-4"),
        ("page", "nope"),
    ],
)
def test_incompatible_word_wrap_width_is_rejected(tmp_path, capsys, owner, value):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    text = root.find("./page/t")
    target = {"text": text, "page": root.find("page"), "CDXML": root}[owner]
    target.set("WordWrapWidth", value)
    _save_consumer(consumer, root, sidecar, payload)
    output = tmp_path / "wrapped.cdxml"
    with pytest.raises(SystemExit) as error:
        _render(source, output, sidecar)
    assert error.value.code == 2
    assert "WordWrapWidth" in capsys.readouterr().err
    assert not output.exists()


def test_wrap_narrower_than_the_measured_line_is_rejected(tmp_path, capsys):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    text = root.findall("./page/t")[1]
    width, _height = _box_span(text)
    text.set("WordWrapWidth", f"{width - 1:.12g}")
    _save_consumer(consumer, root, sidecar, payload)
    output = tmp_path / "narrow.cdxml"
    with pytest.raises(SystemExit) as error:
        _render(source, output, sidecar)
    assert error.value.code == 2
    assert "WordWrapWidth" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize(
    ("owner", "value"),
    [("text", "0"), ("text", "0.0"), ("page", "0"), ("CDXML", "0")],
)
def test_explicit_zero_word_wrap_width_still_reflows(tmp_path, capsys, owner, value):
    source, before, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    text = root.find("./page/t")
    target = {"text": text, "page": root.find("page"), "CDXML": root}[owner]
    target.set("WordWrapWidth", value)
    _save_consumer(consumer, root, sidecar, payload)
    output = tmp_path / "zero-wrap.cdxml"
    assert _render(source, output, sidecar) == 0
    capsys.readouterr()
    original = ET.fromstring(before.read_bytes()).findall("./page/t")
    corrected = ET.fromstring(output.read_bytes()).findall("./page/t")
    moved = float(corrected[2].get("p").split()[0])
    assert moved > float(original[2].get("p").split()[0])


def test_wrap_width_within_tolerance_of_the_measured_line_is_accepted(tmp_path, capsys):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    for text in root.findall("./page/t"):
        width, _height = _box_span(text)
        text.set("WordWrapWidth", f"{width - 0.01:.12g}")
    _save_consumer(consumer, root, sidecar, payload)
    assert _render(source, tmp_path / "recorded.cdxml", sidecar) == 0


def test_inherited_wrap_width_covering_measured_lines_is_accepted(tmp_path, capsys):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    for label in root.findall(".//n/t"):
        x, y = map(float, label.attrib["p"].split())
        label.set("BoundingBox", f"{x} {y - 4} {x + 4} {y}")
    widest = max(_box_span(text)[0] for text in root.findall("./page/t"))
    root.find("page").set("WordWrapWidth", f"{widest + 1:.12g}")
    _save_consumer(consumer, root, sidecar, payload)
    assert _render(source, tmp_path / "inherited.cdxml", sidecar) == 0


def test_rotated_baseline_wrap_width_keeps_the_margin_shift(tmp_path, capsys):
    source, before, consumer, sidecar, payload = _fixture(
        tmp_path, capsys, rotated=True
    )
    root = ET.fromstring(consumer.read_bytes())
    text = root.find("./page/t")
    _width, height = _box_span(text)
    text.set("WordWrapWidth", f"{height:.12g}")
    _save_consumer(consumer, root, sidecar, payload)
    output = tmp_path / "rotated-wrap.cdxml"
    assert _render(source, output, sidecar, width=40) == 0
    capsys.readouterr()
    original = ET.fromstring(before.read_bytes()).find("./page/t")
    corrected = ET.fromstring(output.read_bytes()).find("./page/t")
    ax, ay = map(float, original.get("p").split())
    bx, by = map(float, corrected.get("p").split())
    assert bx == pytest.approx(ax)
    assert by - ay == pytest.approx(6 + 72 / 25.4 + 0.02)


def test_rotated_short_side_wrap_width_is_rejected(tmp_path, capsys):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys, rotated=True)
    root = ET.fromstring(consumer.read_bytes())
    text = root.find("./page/t")
    width, _height = _box_span(text)
    text.set("WordWrapWidth", f"{width:.12g}")
    _save_consumer(consumer, root, sidecar, payload)
    output = tmp_path / "short-wrap.cdxml"
    with pytest.raises(SystemExit) as error:
        _render(source, output, sidecar, width=40)
    assert error.value.code == 2
    assert "WordWrapWidth" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize("width,path", [("1", ".//n/t"), ("0.000000001", "./page/t")])
def test_unproven_wrap_width_cannot_bypass_validation(tmp_path, capsys, width, path):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    root.find(path).set("WordWrapWidth", width)
    _save_consumer(consumer, root, sidecar, payload)
    out = tmp_path / "invalid.cdxml"
    with pytest.raises(SystemExit):
        _render(source, out, sidecar)
    assert "WordWrapWidth" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize("degrees", [0, 15, 30, 45, 60, 90, -45])
def test_oblique_wrap_uses_measured_baseline(degrees):
    import math

    from chemvas.features.export.cdxml_consumer_scene import _Scene
    from chemvas.features.export.cdxml_consumer_text import _validate_word_wrap

    c, s = abs(math.cos(math.radians(degrees))), abs(math.sin(math.radians(degrees)))
    source = ET.Element("t", RotationAngle=str(degrees * 65536))
    measured = deepcopy(source)
    measured.set("BoundingBox", f"0 0 {100 * c + 12 * s} {100 * s + 12 * c}")
    measured.set("WordWrapWidth", "105")
    args = (_Scene(source), source, _Scene(measured), measured)
    size = None
    if abs(degrees) == 45:
        with pytest.raises(ValueError, match="WordWrapWidth"):
            _validate_word_wrap(*args)
        size = (100.0, 12.0)
    _validate_word_wrap(*args, size)
    measured.set("WordWrapWidth", "99")
    with pytest.raises(ValueError, match="WordWrapWidth"):
        _validate_word_wrap(*args, size)


def test_reflow_cannot_move_caption_over_carbon(tmp_path, capsys):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys, rotated=True)
    root = ET.fromstring(consumer.read_bytes())
    root.find("./page/t").set("BoundingBox", "5 -18 18 38")
    _save_consumer(consumer, root, sidecar, payload)
    out = tmp_path / "collision.cdxml"
    with pytest.raises(SystemExit):
        _render(source, out, sidecar, width=40)
    assert "collision with atom" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize("bad", [False, True])
def test_sidecar_measurements_must_match_consumer(tmp_path, capsys, bad):
    source, _, consumer, sidecar, payload = _fixture(tmp_path, capsys)
    root = ET.fromstring(consumer.read_bytes())
    line = root.find("./page/t")
    w, h = _box_span(line)
    payload["unrotated_text_sizes"] = {line.attrib["id"]: [w + int(bad), h]}
    _save_consumer(consumer, root, sidecar, payload)
    out = tmp_path / "sized.cdxml"
    if bad:
        with pytest.raises(SystemExit):
            _render(source, out, sidecar)
        assert "unrotated_text_sizes" in capsys.readouterr().err
        assert not out.exists()
    else:
        assert _render(source, out, sidecar) == 0


@pytest.mark.parametrize("has_size", [False, True])
def test_diagonal_wrap_requires_independent_measurement(tmp_path, capsys, has_size):
    source, _, consumer, sidecar, payload = _fixture(
        tmp_path, capsys, rotated=True, angle=-45
    )
    root = ET.fromstring(consumer.read_bytes())
    text = root.find("./page/t")
    x, y = map(float, text.get("p").split())
    span = (20 + 4) / 2**0.5
    text.set("BoundingBox", f"{x} {y - span} {x + span} {y}")
    text.set("WordWrapWidth", "21")
    if has_size:
        payload["unrotated_text_sizes"] = {text.attrib["id"]: [20, 4]}
    _save_consumer(consumer, root, sidecar, payload)
    out = tmp_path / "diagonal.cdxml"
    if has_size:
        assert _render(source, out, sidecar, width=40) == 0
    else:
        with pytest.raises(SystemExit):
            _render(source, out, sidecar, width=40)
        assert "WordWrapWidth" in capsys.readouterr().err
        assert not out.exists()


@pytest.mark.parametrize(
    "art",
    [
        '<arrow Head3D="10 15 0" Tail3D="0 15 0"/>',
        '<n id="1" p="0 15"/><n id="2" p="10 15"/><b B="1" E="2"/>',
        '<graphic BoundingBox="4 14 6 16"/>',
        '<graphic GraphicType="Oval" Center3D="8 14 0" MajorAxisEnd3D="12 14 0" MinorAxisEnd3D="8 18 0" BoundingBox="12 14 8 14"/>',
        '<curve CurvePoints="4 14 5 15 6 16"/>',
        '<n p="12 14"><t BoundingBox="5 13 14 16"/></n>',
    ],
)
def test_translated_line_checks_artwork_and_keeps_existing_contacts(art):
    from chemvas.features.export.cdxml_caption_clearance import (
        require_clear_translation,
    )

    root = ET.fromstring(f"<CDXML><page>{art}</page></CDXML>")
    with pytest.raises(ValueError, match="new collision"):
        require_clear_translation(root, {0: [(3, 2, 7, 8)]}, {0: [0, 10]})
    require_clear_translation(root, {0: [(3, 12, 7, 18)]}, {0: [0, 1]})
    require_clear_translation(root, {0: [(3, 2, 7, 8)]}, {0: [18, 10]})

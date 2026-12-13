"""What the user sees on paste, after Redo and when another reader opens the XML."""

import xml.etree.ElementTree as ET

import pytest

from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste


def _gap(canvas):
    lines = [
        item.line()
        for items in canvas.runtime_state.bond_graphics_state.bond_items.values()
        for item in items
    ]
    first, second = lines
    return abs(first.y1() - second.y1())


@pytest.mark.parametrize("local", [True, False])
@pytest.mark.parametrize("spacing", ['BondSpacing="36"', 'BondSpacingAbs="7.2"'])
def test_spacing_across_different_document_lengths(views, tmp_path, local, spacing):
    source, target = views
    raw = (
        f'<CDXML BondLength="20" {"" if local else spacing}>'
        '<page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
        '<n id="3" p="100 100"/><n id="4" p="120 100"/>'
        '<b id="5" B="3" E="4" Order="2" DoublePosition="Left" '
        f"{spacing if local else ''}/></fragment></page></CDXML>"
    )
    _open(source, raw.encode())
    session = _open(
        target,
        b'<CDXML BondLength="40" BondSpacing="18">'
        b'<page id="1" BoundingBox="0 0 400 300"/></CDXML>',
    )
    expected = pytest.approx(7.2)
    assert _gap(source) == expected
    assert _paste(target, _copy(source))
    assert _gap(target) == expected
    history = target.services.history_service
    history.undo()
    assert not target.model.atoms
    history.redo()
    assert _gap(target) == expected
    path = tmp_path / "two-lines.cdxml"
    session.save_to_file(str(path))
    _open(target, path.read_bytes())
    assert _gap(target) == expected
    # Drop the embedded Chemvas snapshot and use just the native XML.
    _open(target, ET.tostring(ET.parse(path).getroot()))
    assert _gap(target) == expected


def _label_geometry(view):
    atom_id = next(k for k, a in view.model.atoms.items() if a.element == "NH2")
    atom = view.model.atoms[atom_id]
    item = view.runtime_state.atom_graphics_state.atom_items[atom_id]
    rect = item.sceneBoundingRect()
    return rect.left() - atom.x, rect.top() - atom.y, rect.width(), rect.height()


def test_live_label_geometry_survives_document_font_id_collision(views, tmp_path):
    from tests.test_native_clipboard_attributes import _carbon_bond

    source, target = views
    raw = (
        _carbon_bond("NH2", "7", "2")
        .replace(
            b"<CDXML>",
            b'<CDXML LabelFont="5"><fonttable>'
            b'<font id="5" name="Times New Roman"/></fonttable>',
        )
        .replace(b"<t><s>", b'<t p="137 94"><s font="5" size="16">')
    )
    _open(source, raw)
    session = _open(
        target,
        b'<CDXML LabelFont="5"><fonttable><font id="5" name="Arial"/></fonttable>'
        b'<page id="1" BoundingBox="0 0 400 300"/></CDXML>',
    )
    expected = pytest.approx(_label_geometry(source), abs=0.001)
    assert _paste(target, _copy(source))
    assert _label_geometry(target) == expected
    history = target.services.history_service
    history.undo()
    history.redo()
    assert _label_geometry(target) == expected
    path = tmp_path / "label.cdxml"
    session.save_to_file(str(path))
    root = ET.parse(path).getroot()
    assert root.find("fonttable/font[@id='5']").get("name") == "Arial"
    _open(target, ET.tostring(root))
    assert _label_geometry(target) == expected
    assert _copy(target)["native_structure"]


@pytest.mark.parametrize("order", ["3", "2.5"])
@pytest.mark.parametrize("spacing", ['BondSpacing="36"', 'BondSpacingAbs="7.2"'])
def test_triple_axes_use_full_native_gap(views, order, spacing):
    source, _ = views
    _open(source, _drawing(f'Order="{order}"', spacing))
    ys = sorted(
        item.line().y1()
        for group in source.runtime_state.bond_graphics_state.bond_items.values()
        for item in group
    )
    assert [y - ys[0] for y in ys] == pytest.approx([0, 7.2, 14.4])


def _drawing(bond, metrics):
    return (
        f'<CDXML {metrics}><page id="1" BoundingBox="0 0 400 300">'
        '<fragment id="2"><n id="3" p="100 100"/><n id="4" p="120 100"/>'
        f'<b id="5" B="3" E="4" {bond}/></fragment></page></CDXML>'
    ).encode()


@pytest.mark.parametrize(
    ("style", "metrics", "key", "expected"),
    [
        ("", 'LineWidth="1.7"', "bond_line_width", 1.7),
        ("", "", "bond_line_width", 0.6),
        ('Display="WedgedHashBegin"', 'HashSpacing="4"', "hash_spacing_px", 4),
        ('Display="Bold"', "", "bold_bond_width", 2),
        ('Order="2" DoublePosition="Left"', "", "gap", 3.6),
    ],
)
def test_carbon_bond_preserves_source_metrics(
    views, tmp_path, style, metrics, key, expected
):
    source, target = views
    _open(source, _drawing(style, metrics))
    session = _open(
        target,
        b'<CDXML LineWidth="0.4" BoldWidth="8" HashSpacing="1" BondSpacing="36"><page id="1" BoundingBox="0 0 400 300"/></CDXML>',
    )

    def check(view):
        state = view.runtime_state.bond_graphics_state
        (items,) = state.bond_items.values()
        (dimensions,) = state.native_metrics.values()
        if key == "gap":
            assert _gap(view) == pytest.approx(expected)
        else:
            assert dimensions[key] == pytest.approx(expected)
        if key == "bond_line_width":
            assert items[0].pen().widthF() == pytest.approx(expected)
        if key == "hash_spacing_px":
            assert len(items) == 5

    check(source)
    assert _paste(target, _copy(source))
    check(target)
    history = target.services.history_service
    history.undo()
    assert not target.model.atoms
    history.redo()
    check(target)
    path = tmp_path / "carbon.cdxml"
    session.save_to_file(str(path))
    _open(target, path.read_bytes())
    check(target)
    _open(target, ET.tostring(ET.parse(path).getroot()))
    check(target)


def test_unpositioned_label_keeps_visible_wedge_hatches(views, tmp_path):
    source, target = views
    raw = _drawing('Display="WedgedHashBegin"', 'HashSpacing="4"').replace(
        b'<n id="4" p="120 100"/>',
        b'<n id="4" p="120 100" Element="8" NumHydrogens="0"><t><s>O</s></t></n>',
    )
    _open(source, raw)
    session = _open(
        target,
        b'<CDXML HashSpacing="1"><page id="1" BoundingBox="0 0 400 300"/></CDXML>',
    )

    def count(view):
        (items,) = view.runtime_state.bond_graphics_state.bond_items.values()
        return len(items)

    assert count(source) == 3
    assert _paste(target, _copy(source))
    assert count(target) == count(source)
    path = tmp_path / "wedge.cdxml"
    session.save_to_file(str(path))
    _open(target, ET.tostring(ET.parse(path).getroot()))
    assert count(target) == count(source)


_SOURCE_METRICS = 'BondSpacing="36" BoldWidth="8" HashSpacing="4"'
_DEST_METRICS = (
    b'<CDXML BondSpacing="18" BoldWidth="2" HashSpacing="1">'
    b'<page id="1" BoundingBox="0 0 400 300"/></CDXML>'
)
_STALE_METRICS = ("BondSpacing", "BondSpacingAbs", "BoldWidth", "HashSpacing")


@pytest.mark.parametrize(
    ("style", "order", "kind", "expected"),
    [
        ("double", 2, "gap", 7.2),
        ("bold_in", 1, "bold_bond_width", 8),
        ("hash", 1, "hatches", 5),
    ],
)
def test_restyle_keeps_inherited_source_metrics(views, style, order, kind, expected):
    source, target = views
    _open(source, _drawing("", _SOURCE_METRICS))
    source.services.scene_transform_controller.apply_bond_style(0, style, order)
    live = source.model.bonds[0]
    assert (live.style, live.order) == (style, order)
    _open(target, _DEST_METRICS)

    def check(view):
        state = view.runtime_state.bond_graphics_state
        (items,) = state.bond_items.values()
        (dimensions,) = state.native_metrics.values()
        if kind == "gap":
            assert _gap(view) == pytest.approx(expected)
        elif kind == "hatches":
            assert len(items) == expected
            assert dimensions["hash_spacing_px"] == pytest.approx(4)
        else:
            assert dimensions[kind] == pytest.approx(expected)

    check(source)
    assert _paste(target, _copy(source))
    check(target)


@pytest.mark.parametrize(
    "bond",
    ['Order="2"', 'Display="Bold"', 'Display="WedgedHashBegin"'],
)
def test_converted_single_omits_stale_metrics(views, tmp_path, bond):
    source, target = views
    _open(source, _drawing(bond, _SOURCE_METRICS))
    source.services.scene_transform_controller.apply_bond_style(0, "single", 1)
    session = _open(target, _DEST_METRICS)
    assert _paste(target, _copy(source))
    path = tmp_path / "single.cdxml"
    session.save_to_file(str(path))
    saved = ET.parse(path).getroot().find(".//b")
    assert saved is not None
    for name in _STALE_METRICS:
        assert name not in saved.attrib

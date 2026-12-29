"""Open external structures, save and reimport without the private snapshot."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.features.cdxml_document import parse_cdxml_document

pytestmark = pytest.mark.usefixtures("qt_application")


def _source(content):
    return (
        '<CDXML BondLength="30"><page id="1" BoundingBox="0 0 240 160">'
        + content
        + "</page></CDXML>"
    ).encode()


def _graph(order="1", extra="", label=""):
    return _source(
        '<fragment id="2"><n id="3" p="50 60"/>'
        f'<n id="4" p="80 60" {extra}>{label}</n>'
        f'<b id="5" B="3" E="4" Order="{order}"/></fragment>'
    )


def _round_trip(tmp_path, raw):
    return _round_trip_state(tmp_path, parse_cdxml_document(raw).state)


def _round_trip_state(tmp_path, state):
    path = tmp_path / "saved.cdxml"
    with offscreen_canvas(state, command="external-cdxml") as (_, service):
        service.save_to_file(str(path))
    native = path.read_bytes().split(b"\n<!-- ChemvasDocument:")[0]
    reopened = parse_cdxml_document(native).state
    for key in ("atoms", "bonds"):
        assert reopened["model"][key] == state["model"][key]
    return ET.fromstring(native)


@pytest.mark.parametrize(
    "order", ["dative", "hydrogen", "any", "1 2", "1 1.5", "2 1.5", "5"]
)
def test_external_order(tmp_path, order):
    root = _round_trip(tmp_path, _graph(order))
    bond = next(root.iter("b"))
    assert (bond.get("B"), bond.get("E"), bond.get("Order")) == ("3", "4", order)


@pytest.mark.parametrize(
    ("kind", "attrs", "label"),
    [
        ("MultiAttachment", 'Attachments="3"', ""),
        ("VariableAttachment", 'Attachments="3"', ""),
        ("LinkNode", 'LinkCountLow="1" LinkCountHigh="3"', "<t><s>CH2</s></t>"),
        ("ElementList", 'ElementList="NOT 6 7"', "<t><s>!C,N</s></t>"),
        (
            "AnonymousAlternativeGroup",
            "",
            '<fragment id="9"><n id="10" p="50 51"/><n id="11" p="60 51"/><b id="12" B="10" E="11"/></fragment><t><s>R</s></t>',
        ),
    ],
)
def test_external_node(tmp_path, kind, attrs, label):
    raw = _graph(extra=f'NodeType="{kind}" {attrs}', label=label)
    node = _round_trip(tmp_path, raw).find(".//n[@id='4']")
    assert node.get("NodeType") == kind
    for key, value in ET.fromstring(raw).find(".//n[@id='4']").attrib.items():
        assert node.get(key) == value
    if kind == "AnonymousAlternativeGroup":
        assert node.find("fragment/b").get("E") == "11"


@pytest.mark.parametrize("orbital", ["ovalFilled", "lobeShaded"])
def test_orbital_template(tmp_path, orbital):
    raw = _source(
        f'<graphic id="2" GraphicType="Orbital" OrbitalType="{orbital}" BoundingBox="80 70 50 50"/>'
    )
    assert (
        next(_round_trip(tmp_path, raw).iter("graphic")).get("OrbitalType") == orbital
    )


def test_separate_atom_and_bond_ids(tmp_path):
    raw = _graph(extra='BondOrdering="3"').replace(b'b id="5"', b'b id="3"')
    root = _round_trip(tmp_path, raw)
    bond = next(root.iter("b"))
    assert bond.get("id") == "3"
    assert bond.get("B") == next(root.iter("n")).get("id") != "3"
    assert root.find(".//n[@id='4']").get("BondOrdering") == "3"


def test_generate_coordinates_only_for_complete_graph(tmp_path):
    raw = _graph().replace(b' p="50 60"', b"")
    with pytest.raises(ValueError):
        parse_cdxml_document(raw)
    root = _round_trip(tmp_path, raw.replace(b' p="80 60"', b""))
    assert len({node.attrib["p"] for node in root.iter("n")}) == 2


@pytest.mark.parametrize(
    "raw",
    [
        _graph("nonsense"),
        _graph(extra='NodeType="MultiAttachment" Attachments="8"'),
        _graph().replace(b'E="4"', b'E="6"'),
        _graph().replace(b'id="4"', b'id="3"'),
        _graph().replace(b"80 60", b"80 foo"),
        _graph()[:-10],
    ],
)
def test_invalid_document_remains_rejected(raw):
    with pytest.raises(ValueError):
        parse_cdxml_document(raw)


def test_replacing_query_order_requires_removing_its_caption(tmp_path):
    raw = _graph("any").replace(
        b'Order="any"/>',
        b'Order="any"><objecttag Name="query"><t p="60 45"><s>Any</s></t></objecttag></b>',
    )
    state = parse_cdxml_document(raw).state
    state["model"]["bonds"][0].update(order=2, style="double")
    path = tmp_path / "original.cdxml"
    path.write_bytes(raw)
    with offscreen_canvas(state, command="query-caption") as (_, service):
        with pytest.raises(ValueError, match="Remove the query label 'Any'"):
            service.save_to_file(str(path))
    assert path.read_bytes() == raw
    state["notes"].clear()
    state["cdxml_source"]["items"]["notes"].clear()
    root = _round_trip_state(tmp_path, state)
    assert root.find(".//b").get("Order") == "2"
    assert root.find(".//objecttag/t") is None

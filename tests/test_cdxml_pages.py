"""Multipage CDXML split and single-page replacement contracts."""

import hashlib
import xml.etree.ElementTree as ET
from copy import deepcopy

import pytest

from chemvas.domain.document import cdxml_source
from chemvas.domain.document.cdxml_source import (
    UnsafeCdxmlDeclarationsError,
    reject_unsafe_cdxml_declarations,
)
from chemvas.features import cdxml_pages
from chemvas.features.cdxml_document import embed_document, parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.features.cdxml_pages import (
    PAGE_SOURCE_ATTRIBUTE,
    replace_page,
    split_pages,
)

# Page 3's IDs (208-210) are exactly the IDs the importer gives page 2's
# unnumbered texts and the writer gives a new object on page 2, so a real edit
# of page 2 must renumber them.
MULTI = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE CDXML SYSTEM "http://www.cambridgesoft.com/xml/cdxml.dtd">
<CDXML LabelFont="3" LabelSize="10" CaptionFont="3" CaptionSize="10" BondLength="20">
<colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/><color r="0" g="0" b="1"/></colortable>
<fonttable><font id="3" charset="iso-8859-1" name="Arial"/></fonttable>
<page id="100" BoundingBox="0 0 400 300">
<fragment id="101"><n id="102" p="50 60"/><n id="103" p="70 60" Element="8"><t><s font="3" size="10" face="96">O</s></t></n><b id="104" B="102" E="103"/></fragment>
<t id="105" p="50 100"><s font="3" size="10" color="4">First</s></t>
</page>
<page id="200" BoundingBox="0 0 400 300">
<fragment id="201"><n id="202" p="50 60"/><n id="203" p="70 60" Element="7"><t><s font="3" size="10" face="96">N</s></t></n><b id="204" B="202" E="203"/></fragment>
<arrow id="205" Tail3D="150 80 0" Head3D="200 80 0" ArrowheadHead="Full"/>
<t p="50 120"><s font="3" size="10">Unnumbered</s></t>
<scheme id="206"><step id="207" ReactionStepReactants="201" ReactionStepArrows="205"/></scheme>
</page>
<page id="208" BoundingBox="0 0 400 300">
<fragment id="209"><n id="210" p="50 60"/></fragment>
</page>
</CDXML>
<!-- ChemvasDocument:0000000000000000000000000000000000000000000000000000000000000000:e30= -->
"""

DEEP = b"<CDXML><page>" + b"<group>" * 300 + b"</group>" * 300 + b"</page></CDXML>"

NO_PAGE_IDS = (
    b'<CDXML><page><fragment id="1"><n id="2" p="10 10"/></fragment></page>'
    b'<page><fragment id="3"><n id="4" p="10 10"/></fragment></page></CDXML>'
)


# Finding: the target page has no object IDs, so ID heuristics cannot tell
# that page 2 is offered for page 1.
EMPTY_TARGET = (
    b'<CDXML><page/><page><fragment id="3"><n id="4" p="10 10"/></fragment>'
    b"</page></CDXML>"
)

# BOM-less UTF-16LE decodes as NUL-interleaved UTF-8, which expat detects
# and parses as UTF-16, entity declaration included.
UTF16_ENTITY = (
    '<?xml version="1.0" encoding="UTF-16"?>\n'
    '<!DOCTYPE CDXML [<!ENTITY a "x">]>\n'
    '<CDXML><page id="1"><t id="2"><s>&a;</s></t></page><page id="3"/></CDXML>'
).encode("utf-16-le")
UTF16_PLAIN = "<CDXML><page/><page/></CDXML>".encode("utf-16-le")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def provenance(raw, number):
    return f"{digest(raw)}:{number}"


def canon(element):
    copy = deepcopy(element)
    copy.tail = None
    return ET.canonicalize(ET.tostring(copy, encoding="unicode"), strip_text=True)


def pages_of(raw):
    return ET.fromstring(raw).findall("page")


def mutate(data, change):
    root = ET.fromstring(data)
    change(root)
    return ET.tostring(root, encoding="utf-8")


def ids(element):
    return {e.get("id") for e in element.iter() if e.get("id")}


def values(element):
    """Exact tag, attribute, text and tail values; unlike ``canon``, no normalizing."""
    return [(e.tag, dict(e.attrib), e.text, e.tail) for e in element.iter()]


def test_split_pages_are_standalone_documents_with_shared_resources():
    original = ET.fromstring(MULTI)
    pages = split_pages(MULTI)
    assert len(pages) == 3
    for number, (data, page) in enumerate(
        zip(pages, original.findall("page"), strict=True), start=1
    ):
        assert b"ChemvasDocument" not in data
        root = ET.fromstring(data)
        assert root.attrib == {
            **original.attrib,
            PAGE_SOURCE_ATTRIBUTE: provenance(MULTI, number),
        }
        assert [canon(p) for p in root.findall("page")] == [canon(page)]
        for table in ("colortable", "fonttable"):
            assert canon(root.find(table)) == canon(original.find(table))
        parse_cdxml_document(data)
    # The shared color table still gives page 1's caption its blue run.
    notes = parse_cdxml_document(pages[0]).state["notes"]
    assert "#0000ff" in notes[0]["html"]


# &#13; is the only way a carriage return survives XML parsing; written raw it
# would reparse as a newline.
CARRIAGE_RETURNS = MULTI.replace(b">First<", b">First&#13;line<").replace(
    b">Unnumbered<", b">Un&#13;numbered&#13;<"
)


def test_carriage_returns_survive_split_and_unedited_replace():
    assert b"&#13;" in CARRIAGE_RETURNS
    original = pages_of(CARRIAGE_RETURNS)
    assert original[0].find('.//t[@id="105"]/s').text == "First\rline"
    pages = split_pages(CARRIAGE_RETURNS)
    for data, page in zip(pages, original, strict=True):
        assert b"\r" not in data
        assert values(pages_of(data)[0]) == values(page)
    for index in range(3):
        result = replace_page(CARRIAGE_RETURNS, index, pages[index])
        assert b"\r" not in result
        assert b"&#13;" in result
        # Compared with the original's parsed values, not another round trip
        # through this module's serializer.
        assert [values(p) for p in pages_of(result)] == [values(p) for p in original]


def test_multipage_document_is_still_refused_by_the_single_page_reader():
    with pytest.raises(ValueError, match="exactly one page"):
        parse_cdxml_document(MULTI)


@pytest.mark.parametrize("index", [0, 1, 2])
def test_unedited_page_replaces_to_the_same_document(index):
    result = replace_page(MULTI, index, split_pages(MULTI)[index])
    assert canon(ET.fromstring(result)) == canon(ET.fromstring(MULTI))
    assert b"ChemvasDocument" not in result
    assert PAGE_SOURCE_ATTRIBUTE.encode() not in result


@pytest.mark.parametrize(
    "size,orientation,custom,expected",
    [
        ("A4", "portrait", None, (595, 842)),
        ("A4", "landscape", None, (842, 595)),
        ("Custom", "portrait", [127.25, 76.2], (127.25 * 72 / 25.4, 216)),
    ],
)
def test_replaced_page_retains_resized_sheet_and_drawing_coordinates(
    size, orientation, custom, expected
):
    source = MULTI.replace(
        b'id="200" BoundingBox="0 0 400 300"',
        b'id="200" Width="400" Height="300" BoundingBox="10 20 410 320"',
    )
    state = parse_cdxml_document(split_pages(source)[1]).state
    settings = state["settings"]
    settings.update(sheet_size=size, sheet_orientation=orientation)
    if custom is None:
        del settings["sheet_custom_size_mm"]
    else:
        settings["sheet_custom_size_mm"] = custom
    saved = embed_document(update_native_document(state), state)
    merged = replace_page(source, 1, saved)
    before, after = pages_of(source), pages_of(merged)
    for index in (0, 2):
        assert canon(after[index]) == canon(before[index])
    width, height = expected
    assert float(after[1].get("Width")) == pytest.approx(width)
    assert float(after[1].get("Height")) == pytest.approx(height)
    assert list(map(float, after[1].get("BoundingBox").split())) == pytest.approx(
        [210 - width / 2, 170 - height / 2, 210 + width / 2, 170 + height / 2]
    )
    reopened = parse_cdxml_document(split_pages(merged)[1]).state
    assert reopened["settings"]["sheet_custom_size_mm"] == pytest.approx(
        [width * 25.4 / 72, height * 25.4 / 72]
    )
    assert reopened["model"] == state["model"]
    assert reopened["arrows"] == state["arrows"]


def test_replace_recovers_sheet_resize_saved_only_in_an_older_snapshot():
    extracted = split_pages(MULTI)[1]
    state = parse_cdxml_document(extracted).state
    # Older Chemvas saves wrote the drawing changes into native XML but
    # recorded a sheet resize only in the attached editing snapshot.
    state["model"]["atoms"][0]["x"] += 5
    native = update_native_document(state)
    state["settings"].update(sheet_size="A4", sheet_orientation="portrait")
    del state["settings"]["sheet_custom_size_mm"]
    edited = embed_document(native, state)
    merged = replace_page(MULTI, 1, edited)
    assert b"ChemvasDocument" not in merged
    before, after = pages_of(MULTI), pages_of(merged)
    assert [canon(after[i]) for i in (0, 2)] == [canon(before[i]) for i in (0, 2)]
    assert after[1].get("BoundingBox") == "-97.5 -271.0 497.5 571.0"
    reopened = parse_cdxml_document(split_pages(merged)[1]).state
    assert reopened["settings"]["sheet_custom_size_mm"] == pytest.approx(
        [595 * 25.4 / 72, 842 * 25.4 / 72]
    )
    assert reopened["model"] == state["model"]


@pytest.mark.parametrize("kind", ["stale", "unrelated", "invalid", "native-resize"])
def test_replace_keeps_native_size_without_a_matching_legacy_resize(kind):
    pages = split_pages(MULTI)
    native = pages[1]
    state = parse_cdxml_document(pages[0] if kind == "unrelated" else native).state
    state["settings"].update(sheet_size="Letter", sheet_orientation="landscape")
    del state["settings"]["sheet_custom_size_mm"]
    if kind == "native-resize":
        native = native.replace(b"0 0 400 300", b"0 0 310 210")
    edited = embed_document(native, state)
    if kind == "stale":
        edited = edited.replace(b"Unnumbered", b"Changed externally")
    if kind == "invalid":
        edited = edited.rsplit(b":", 1)[0] + b":e30= -->\n"
    merged = replace_page(MULTI, 1, edited)
    assert pages_of(merged)[1].attrib == pages_of(native)[0].attrib
    assert b"ChemvasDocument" not in merged


def test_edited_page_roundtrip_keeps_siblings_and_renumbers_collisions():
    state = parse_cdxml_document(split_pages(MULTI)[1]).state
    state["model"]["atoms"][0]["x"] += 5
    arrow = deepcopy(state["arrows"][0])
    arrow["start"] = [arrow["start"][0], arrow["start"][1] + 40]
    arrow["end"] = [arrow["end"][0], arrow["end"][1] + 40]
    arrow["color"] = "#ff0000"
    state["arrows"].append(arrow)
    state["cdxml_source"]["items"]["arrows"].append(None)
    written = update_native_document(state)
    # The real importer and native writer keep the page's provenance.
    assert ET.fromstring(written).get(PAGE_SOURCE_ATTRIBUTE) == provenance(MULTI, 2)

    result = replace_page(MULTI, 1, written)

    before, after = pages_of(MULTI), pages_of(result)
    assert [p.get("id") for p in after] == ["100", "200", "208"]
    assert canon(after[0]) == canon(before[0])
    assert canon(after[2]) == canon(before[2])
    edited = after[1]
    assert edited.find('.//n[@id="202"]').get("p") == "55 60"
    assert ids(edited).isdisjoint({"208", "209", "210"})
    step = edited.find(".//step")
    assert step.get("ReactionStepReactants") == "201"
    assert step.get("ReactionStepArrows") == "205"
    arrows = {e.get("id"): e for e in edited.iter("arrow")}
    assert set(arrows) - {"205"} == {"213"}
    assert arrows["213"].get("color") == "5"
    colors = ET.fromstring(result).find("colortable")
    assert [c.attrib for c in colors] == [
        *(c.attrib for c in ET.fromstring(MULTI).find("colortable")),
        {"r": "1", "g": "0", "b": "0"},
    ]

    again = split_pages(result)
    reopened = parse_cdxml_document(again[1]).state
    assert reopened["model"]["atoms"][0]["x"] == state["model"]["atoms"][0]["x"]
    assert len(reopened["arrows"]) == 2
    assert canon(pages_of(again[2])[0]) == canon(before[2])
    assert ET.fromstring(result).attrib == ET.fromstring(MULTI).attrib


def test_snapshot_from_a_saved_page_is_not_carried_into_the_document():
    state = parse_cdxml_document(split_pages(MULTI)[0]).state
    written = update_native_document(state)
    assert pages_of(written)[0].attrib == pages_of(MULTI)[0].attrib
    saved = embed_document(written, state)
    assert b"ChemvasDocument" in saved
    assert ET.fromstring(saved).get(PAGE_SOURCE_ATTRIBUTE) == provenance(MULTI, 1)

    result = replace_page(MULTI, 0, saved)

    assert b"ChemvasDocument" not in result
    assert canon(pages_of(result)[0]) == canon(pages_of(written)[0])
    with pytest.raises(ValueError, match="exactly one page"):
        parse_cdxml_document(result)


def test_added_font_is_merged_without_changing_shared_fonts():
    def add_font(root):
        ET.SubElement(root.find("fonttable"), "font", id="9", name="Times")
        root.find('.//t[@id="105"]/s').set("font", "9")

    result = replace_page(MULTI, 0, mutate(split_pages(MULTI)[0], add_font))
    fonts = ET.fromstring(result).find("fonttable")
    assert [f.attrib for f in fonts] == [
        {"id": "3", "charset": "iso-8859-1", "name": "Arial"},
        {"id": "9", "name": "Times"},
    ]
    assert pages_of(result)[0].find('.//t[@id="105"]/s').get("font") == "9"
    assert canon(pages_of(result)[1]) == canon(pages_of(MULTI)[1])


def _without_color_table(root):
    root.remove(root.find("colortable"))
    del root.find('.//t[@id="105"]/s').attrib["color"]


def test_new_color_table_keeps_the_implicit_defaults_of_other_pages():
    raw = mutate(MULTI, _without_color_table)
    white, black, red = ("1", "1", "1"), ("0", "0", "0"), ("1", "0", "0")

    def add_table(source, *rgb):
        def change(root):
            table = ET.Element("colortable")
            for r, g, b in rgb:
                ET.SubElement(table, "color", r=r, g=g, b=b)
            root.insert(0, table)

        return mutate(split_pages(source)[2], change)

    root = ET.fromstring(replace_page(raw, 2, add_table(raw, white, black, red)))
    assert [child.tag for child in root][:2] == ["fonttable", "colortable"]
    assert len(root.find("colortable")) == 3
    with pytest.raises(ValueError, match="default colors"):
        replace_page(raw, 2, add_table(raw, red))

    # Page 1 names index 4, undefined without a table; it must not turn red.
    dangling = mutate(MULTI, lambda root: root.remove(root.find("colortable")))
    with pytest.raises(ValueError, match="color index 4"):
        replace_page(dangling, 2, add_table(dangling, white, black, red))


def test_added_ids_named_by_known_references_are_renumbered_together():
    def add_objects(root):
        page = root.find("page")
        ET.SubElement(
            page, "graphic", id="208", GraphicType="Line", BoundingBox="0 0 10 10"
        )
        scheme = ET.SubElement(page, "scheme", id="209")
        ET.SubElement(scheme, "step", id="210", ReactionStepArrows="208")

    result = replace_page(MULTI, 1, mutate(split_pages(MULTI)[1], add_objects))
    edited = pages_of(result)[1]
    assert edited.find("graphic").get("id") == "211"
    schemes = edited.findall("scheme")
    assert [s.get("id") for s in schemes] == ["206", "212"]
    assert schemes[1].find("step").attrib == {
        "id": "213",
        "ReactionStepArrows": "211",
    }
    assert canon(pages_of(result)[2]) == canon(pages_of(MULTI)[2])


def _change_color(root):
    root.find("colortable")[2].set("b", "0.5")


def _drop_fonts(root):
    root.remove(root.find("fonttable"))


def _change_root(root):
    root.set("BondLength", "30")


def _add_shared_object(root):
    root.insert(0, ET.Element("templategrid"))


def _unknown_reference_to_added_id(root):
    ET.SubElement(root.find("page"), "graphic", id="208", CustomLinkIDs="208")


def _foreign_reference(root):
    root.find(".//step").set("ReactionStepReactants", "210")


def _second_page(root):
    ET.SubElement(root, "page", id="999")


@pytest.mark.parametrize(
    "change,message",
    [
        (_change_color, "shared colors"),
        (_drop_fonts, "font table"),
        (_change_root, "document settings"),
        (_add_shared_object, "objects shared"),
        (_unknown_reference_to_added_id, "renumber"),
        (_foreign_reference, "another page|each other"),
        (_second_page, "single-page"),
    ],
)
def test_unsafe_edits_are_refused(change, message):
    with pytest.raises(ValueError, match=message):
        replace_page(MULTI, 1, mutate(split_pages(MULTI)[1], change))


@pytest.mark.parametrize(
    "edited",
    [
        b'<!DOCTYPE CDXML [<!ENTITY a "x">]><CDXML><page id="200"/></CDXML>',
        b"<CDXML><page id='200'>",
        b"\xff\xfe",
        b'<other><page id="200"/></other>',
    ],
)
def test_dangerous_or_malformed_edited_pages_are_refused(edited):
    with pytest.raises(ValueError):
        replace_page(MULTI, 1, edited)


def test_page_identity_is_checked():
    with pytest.raises(ValueError, match="page 3, not page 2"):
        replace_page(MULTI, 1, split_pages(MULTI)[2])
    with pytest.raises(ValueError, match="page 2, not page 1"):
        replace_page(NO_PAGE_IDS, 0, split_pages(NO_PAGE_IDS)[1])

    def other_page_id(root):
        root.find("page").set("id", "208")

    with pytest.raises(ValueError, match="page ID"):
        replace_page(MULTI, 1, mutate(split_pages(MULTI)[1], other_page_id))

    # Provenance names page 1, but the content is page 2's: still refused.
    def page_two_content(root):
        page = root.find("page")
        page.remove(page.find("fragment"))
        page.append(pages_of(NO_PAGE_IDS)[1].find("fragment"))

    with pytest.raises(ValueError, match="does not derive"):
        replace_page(
            NO_PAGE_IDS, 0, mutate(split_pages(NO_PAGE_IDS)[0], page_two_content)
        )


def test_page_from_another_page_is_refused_when_the_target_has_no_ids():
    with pytest.raises(ValueError, match="page 2, not page 1"):
        replace_page(EMPTY_TARGET, 0, split_pages(EMPTY_TARGET)[1])
    result = replace_page(EMPTY_TARGET, 1, split_pages(EMPTY_TARGET)[1])
    assert canon(ET.fromstring(result)) == canon(ET.fromstring(EMPTY_TARGET))


def test_complete_redraw_of_an_id_less_page_may_reuse_a_sibling_id():
    raw = (
        b'<CDXML><page><arrow id="1" Tail3D="0 0 0" Head3D="50 0 0"/></page>'
        b'<page><arrow id="2" Tail3D="0 40 0" Head3D="50 40 0"/></page></CDXML>'
    )

    def redraw(root):
        page = root.find("page")
        page.remove(page.find("arrow"))
        ET.SubElement(page, "arrow", id="2", Tail3D="0 0 0", Head3D="80 0 0")

    result = replace_page(raw, 0, mutate(split_pages(raw)[0], redraw))

    first, second = pages_of(result)
    assert [(e.get("id"), e.get("Head3D")) for e in first.iter("arrow")] == [
        ("3", "80 0 0")
    ]
    assert values(second) == values(pages_of(raw)[1])


def test_copy_of_another_page_is_refused_even_with_valid_provenance():
    # An ID-less page offered for page 1 that is page 2's content verbatim.
    def copy_of_page_two(root):
        page = root.find("page")
        page.clear()
        page.extend(deepcopy(list(pages_of(NO_PAGE_IDS)[1])))

    with pytest.raises(ValueError, match="does not derive"):
        replace_page(
            NO_PAGE_IDS, 0, mutate(split_pages(NO_PAGE_IDS)[0], copy_of_page_two)
        )


def test_page_extracted_before_a_newer_source_edit_is_refused():
    extracted = split_pages(MULTI)[0]
    newer = MULTI.replace(b'<n id="102" p="50 60"/>', b'<n id="102" p="55 60"/>')
    assert newer != MULTI
    # Page ID, root settings and shared tables all still match.
    with pytest.raises(ValueError, match="different version"):
        replace_page(newer, 0, extracted)
    # A change to another page also makes the extraction stale.
    elsewhere = MULTI.replace(b'<n id="210" p="50 60"/>', b'<n id="210" p="9 9"/>')
    with pytest.raises(ValueError, match="different version"):
        replace_page(elsewhere, 0, extracted)


def _drop_provenance(root):
    del root.attrib[PAGE_SOURCE_ATTRIBUTE]


def _malformed_provenance(root):
    root.set(PAGE_SOURCE_ATTRIBUTE, root.get(PAGE_SOURCE_ATTRIBUTE).upper())


def _zero_page_provenance(root):
    root.set(PAGE_SOURCE_ATTRIBUTE, f"{digest(MULTI)}:0")


@pytest.mark.parametrize(
    "change,message",
    [
        (_drop_provenance, "does not record"),
        (_malformed_provenance, "invalid ChemvasPageSource"),
        (_zero_page_provenance, "invalid ChemvasPageSource"),
    ],
)
def test_missing_or_invalid_provenance_is_refused(change, message):
    with pytest.raises(ValueError, match=message):
        replace_page(MULTI, 1, mutate(split_pages(MULTI)[1], change))


def test_extracted_page_is_refused_as_a_source_document():
    extracted = split_pages(MULTI)[0]
    with pytest.raises(ValueError, match="extracted from another document"):
        split_pages(extracted)
    with pytest.raises(ValueError, match="extracted from another document"):
        replace_page(extracted, 0, extracted)


def test_other_root_attributes_are_kept_unchanged():
    raw = (
        b'<CDXML Name="set" ChemvasPageSourceNote="mine" Comment="ChemvasPageSource">'
        b'<page id="1"/><page id="2"/></CDXML>'
    )
    pages = split_pages(raw)
    for number, page in enumerate(pages, start=1):
        assert ET.fromstring(page).attrib == {
            **ET.fromstring(raw).attrib,
            PAGE_SOURCE_ATTRIBUTE: provenance(raw, number),
        }
    result = replace_page(raw, 1, pages[1])
    assert ET.fromstring(result).attrib == ET.fromstring(raw).attrib


@pytest.mark.parametrize("index", [-1, 3, True, 1.0])
def test_invalid_page_index_is_refused(index):
    with pytest.raises(ValueError, match="index"):
        replace_page(MULTI, index, split_pages(MULTI)[0])


@pytest.mark.parametrize(
    "raw,message",
    [
        (MULTI.replace(b'<n id="210"', b'<n id="201"'), "Duplicate"),
        (
            MULTI.replace(
                b'<fragment id="209">',
                b'<scheme id="211"><step id="212" ReactionStepReactants="101"/>'
                b'</scheme><fragment id="209">',
            ),
            "each other",
        ),
        (
            b'<CDXML><page id="1"><group id="2"><page id="3"/></group></page></CDXML>',
            "nested",
        ),
        (b"<CDXML><fonttable/></CDXML>", "no pages"),
        (b'<!DOCTYPE CDXML [<!ENTITY a "x">]><CDXML><page/></CDXML>', "entity"),
        (b"<page/>", "not a CDXML"),
        (DEEP, "too deeply"),
    ],
)
def test_split_refuses_unsafe_documents(raw, message):
    with pytest.raises(ValueError, match=message):
        split_pages(raw)


def test_size_limits_cannot_be_bypassed(monkeypatch):
    monkeypatch.setattr(cdxml_pages, "MAX_DOCUMENT_BYTES", len(MULTI) - 1)
    with pytest.raises(ValueError, match="byte limit"):
        split_pages(MULTI)
    with pytest.raises(ValueError, match="byte limit"):
        replace_page(MULTI, 0, b"<CDXML><page/></CDXML>")
    monkeypatch.undo()

    # Each input fits, but the merged document would not.
    raw = b'<CDXML><page id="1"/><page id="2"><t id="3"><s>%s</s></t></page></CDXML>'
    raw = raw % (b"x" * 1000)
    edited = b'<CDXML %s="%s"><page id="1"><t id="4"><s>%s</s></t></page></CDXML>' % (
        PAGE_SOURCE_ATTRIBUTE.encode(),
        provenance(raw, 1).encode(),
        b"y" * 1000,
    )
    monkeypatch.setattr(
        cdxml_pages, "MAX_DOCUMENT_BYTES", max(len(raw), len(edited)) + 50
    )
    with pytest.raises(ValueError, match="Merged CDXML document exceeds"):
        replace_page(raw, 0, edited)
    monkeypatch.undo()

    # Shared resources are copied into every page; the copies count too.
    names = "".join(f'<font id="{i}" name="{"F" * 200}"/>' for i in range(20))
    amplified = (
        f"<CDXML><fonttable>{names}</fonttable>".encode()
        + b"<page/>" * 50
        + b"</CDXML>"
    )
    monkeypatch.setattr(cdxml_pages, "MAX_DOCUMENT_BYTES", len(amplified))
    with pytest.raises(ValueError, match="size limit"):
        split_pages(amplified)


def _fonts(count):
    def add(root):
        table = ET.Element("fonttable")
        for identity in range(10, 10 + count):
            ET.SubElement(table, "font", id=str(identity), name="Times")
        root.insert(0, table)

    return add


def test_replacement_validates_the_last_page_even_when_editing_the_first(monkeypatch):
    raw = b"<CDXML><page/><page/><page><t>" + b"x" * 1000 + b"</t></page></CDXML>"
    first = split_pages(raw)[0]
    monkeypatch.setattr(cdxml_source, "MAX_CDXML_SOURCE_BYTES", 500)
    with pytest.raises(ValueError, match="page 3 cannot become a standalone document"):
        replace_page(raw, 0, first)


def test_merged_document_that_cannot_be_split_again_is_refused(monkeypatch):
    monkeypatch.setattr(cdxml_pages, "MAX_DOCUMENT_BYTES", 2000)
    raw = b"<CDXML>" + b"".join(b'<page id="%d"/>' % i for i in range(1, 11))
    raw += b"</CDXML>"
    first = split_pages(raw)[0]

    # Added fonts are copied into all ten pages on the next split.
    with pytest.raises(ValueError, match="could not be split into pages again"):
        replace_page(raw, 0, mutate(first, _fonts(20)))

    result = replace_page(raw, 0, mutate(first, _fonts(2)))
    assert len(split_pages(result)) == 10


@pytest.mark.parametrize("raw", [UTF16_ENTITY, UTF16_PLAIN])
def test_nul_interleaved_utf16_is_refused_before_parsing(raw):
    raw.decode("utf-8")  # Decodes, so only the NUL check stops it.
    with pytest.raises(ValueError, match="UTF-8"):
        split_pages(raw)
    with pytest.raises(ValueError, match="UTF-8"):
        replace_page(MULTI, 1, raw)
    with pytest.raises(ValueError, match="UTF-8"):
        replace_page(raw, 0, split_pages(MULTI)[0])


def test_declaration_guard_rejects_nul_interleaved_utf16_entities():
    with pytest.raises(UnsafeCdxmlDeclarationsError):
        reject_unsafe_cdxml_declarations(UTF16_ENTITY.decode("utf-8"))

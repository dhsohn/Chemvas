"""Split multipage native CDXML into single pages and merge one edited page back.

The single-page editing contract (ADR 0058) is unchanged: every page becomes a
standalone native document carrying the shared root resources, is edited with
the ordinary preserving importer and native writer, and is then put back by its
zero-based index. Sibling pages and existing resource entries are never
rewritten. IDs the edit added that collide with another page are renumbered
only where every reference to them is understood; anything else is refused.

Every extracted page records the SHA-256 of the exact source bytes and its
page number in a Chemvas-only root attribute. The preserving importer and the
native writer keep root attributes, so the record survives ordinary saves of
the page. Replacement requires it to name the same bytes and page, which stops
a page from going back into another page or into a newer version of the
document, and strips it: a multipage document never carries it.

Snapshot comments are not carried in either direction: a Chemvas snapshot is
bound to the bytes of one single-page file and would be stale in any other.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from itertools import chain
from typing import TYPE_CHECKING, Any, cast

from chemvas.domain.document import MAX_DOCUMENT_BYTES
from chemvas.domain.document.cdxml_source import (
    UnsafeCdxmlDeclarationsError,
    parse_native_xml,
    reject_unsafe_cdxml_declarations,
)
from chemvas.domain.document.sheet import sheet_dimensions_points
from chemvas.features.cdxml_document import bound_snapshot_state
from chemvas.features.cdxml_reference_policy import REFERENCE_KEYS

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

MAX_PAGES = 1000
# Native CDXML is shallow (page, group, fragment, node, nested fragment, text,
# run). The limit keeps recursive copy and serialization away from Python's
# recursion limit for hostile input.
MAX_NESTING_DEPTH = 256
# Font and object-tag IDs live outside the object namespace, as in the
# importer and the native writer.
_UNNAMESPACED = frozenset({"font", "objecttag"})
_TABLES = frozenset({"colortable", "fonttable"})
_FONT_REFERENCES = ("font", "LabelFont", "CaptionFont")
_COLOR_REFERENCES = ("color", "bgcolor")
# Attributes whose tokens are object IDs. These are validated across pages and
# rewritten when an added ID is renumbered.
_REFERENCES = frozenset(
    {
        *REFERENCE_KEYS,
        "B",
        "E",
        "ChemicalPropertyDisplayID",
        "ConnectionOrder",
        "Attachments",
        "ReactionStepPlusses",
        "ReactionStepObjectsBetweenArrowAndPlus",
    }
)
# Other attribute names that might hold object IDs. They are never rewritten;
# an added ID mentioned in one of them is not renumbered but refused.
_REFERENCE_LIKE_SUFFIXES = (
    "ID",
    "IDs",
    "Objects",
    "Ordering",
    "Reactants",
    "Products",
    "Arrows",
    "Plusses",
    "Map",
)
_DECLARATION = b'<?xml version="1.0" encoding="UTF-8"?>\n'
# Root attribute of an extracted page: "<source SHA-256>:<page number>".
PAGE_SOURCE_ATTRIBUTE = "ChemvasPageSource"
_PAGE_SOURCE = re.compile(r"([0-9a-f]{64}):([1-9][0-9]{0,3})")


def split_pages(raw: bytes) -> list[bytes]:
    """Return one standalone single-page native CDXML document per page."""
    return list(_iter_split_pages(raw))


def _iter_split_pages(raw: bytes) -> Iterator[bytes]:
    """Validate and serialize each standalone page in document order."""
    root = _parse_document(raw, "CDXML document")
    _reject_page_source(root, "CDXML document")
    pages = root.findall("page")
    if len(pages) > MAX_PAGES:
        raise ValueError(f"CDXML documents may contain at most {MAX_PAGES} pages.")
    _reject_foreign_references(root, _object_owners(root))
    digest = hashlib.sha256(raw).hexdigest()
    # Shared resources are copied into every page. Bound the amplification
    # before building anything.
    budget = 2 * MAX_DOCUMENT_BYTES
    shared = ET.Element(root.tag, _page_attributes(root, digest, len(pages)))
    # Keep each page at its original position among shared resources, even
    # when tables or other shared objects appear between pages.
    positions = []
    for child in root:
        if child.tag == "page":
            positions.append(len(shared))
        else:
            shared.append(child)
    if len(_serialize(shared)) * len(pages) + len(raw) > budget:
        raise ValueError("Splitting this CDXML document exceeds the size limit.")
    total = 0
    for number, page in enumerate(pages, start=1):
        document = ET.Element(root.tag, _page_attributes(root, digest, number))
        document.text = root.text
        # Serialization only reads the subtrees. Each output owns its bytes.
        document.extend(shared)
        document.insert(positions[number - 1], page)
        data = _serialize(document)
        total += len(data)
        if total > budget:
            raise ValueError("Splitting this CDXML document exceeds the size limit.")
        try:
            parse_native_xml(data.decode("utf-8"))
        except ValueError as exc:
            raise ValueError(
                f"CDXML page {number} cannot become a standalone document: {exc}"
            ) from exc
        yield data


def replace_page(raw: bytes, index: int, edited: bytes) -> bytes:
    """Replace page ``index`` (zero-based) with an edited single-page export.

    ``edited`` must be a page :func:`split_pages` produced from exactly these
    bytes for the same page, as saved by the native writer. Existing resource
    entries must be unchanged; appended fonts and colors are merged. Nothing
    is returned unless the whole merged document validates and splits again.
    """
    if isinstance(index, bool) or not isinstance(index, int):
        raise ValueError("CDXML page index must be an integer.")
    root = _parse_document(raw, "CDXML document")
    _reject_page_source(root, "CDXML document")
    pages = root.findall("page")
    if not 0 <= index < len(pages):
        raise ValueError(
            f"CDXML page index {index} is out of range for {len(pages)} page(s)."
        )
    owners = _object_owners(root)
    _reject_foreign_references(root, owners)
    edited_root = _parse_document(edited, "Edited CDXML page")
    try:
        parse_native_xml(ET.tostring(edited_root, encoding="unicode"))
    except ValueError as exc:
        raise ValueError(
            f"Edited CDXML page is not a single-page native document: {exc}"
        ) from exc
    provenance = _take_page_source(edited_root, raw, index)
    original = pages[index]
    replacement = edited_root.find("page")
    assert replacement is not None
    if replacement.get("id") != original.get("id"):
        raise ValueError(
            f"Edited CDXML page has page ID {replacement.get('id')!r}, but page "
            f"{index + 1} has ID {original.get('id')!r}. The document was not changed."
        )
    if edited_root.attrib != root.attrib:
        raise ValueError(
            "Edited CDXML page changed document settings shared by all pages."
        )
    _require_same_shared_objects(root, edited_root)
    siblings = [child for child in root if child is not original]
    _merge_fonts(root, edited_root, siblings)
    _merge_colors(root, edited_root, siblings)
    _renumber_added_ids(
        replacement,
        [child for child in siblings if child.tag == "page"],
        owners,
        index,
        identified=original.get("id") is not None,
    )
    _restore_legacy_page_size(edited, original, replacement, provenance)
    position = list(root).index(original)
    replacement.tail = original.tail
    root.remove(original)
    root.insert(position, replacement)
    _reject_foreign_references(root, _object_owners(root))
    result = _serialize(root)
    if len(result) > MAX_DOCUMENT_BYTES:
        raise ValueError("Merged CDXML document exceeds the document byte limit.")
    # Resources the edit added are copied into every page on the next split,
    # so a merged document within the byte limit can still be unsplittable.
    try:
        # Fully validate the split without retaining every standalone file.
        for _ in _iter_split_pages(result):
            pass
    except ValueError as exc:
        raise ValueError(
            f"The merged CDXML document could not be split into pages again: {exc} "
            "The document was not changed."
        ) from exc
    return result


def apply_extracted_page_size(page: ET.Element, state: dict[str, Any]) -> None:
    """Write only a deliberate sheet resize, keeping the drawing origin fixed."""

    def dimensions(settings: dict[str, Any]) -> tuple[float, float]:
        return sheet_dimensions_points(
            settings["sheet_size"],
            settings["sheet_orientation"],
            settings.get("sheet_custom_size_mm"),
        )

    source = state["cdxml_source"]
    width, height = dimensions(state["settings"])
    if (width, height) == dimensions(source["baseline"]["settings"]):
        return
    x, y = source["offset"]
    bounds = x - width / 2, y - height / 2, x + width / 2, y + height / 2
    page.set("Width", str(width))
    page.set("Height", str(height))
    page.set("BoundingBox", " ".join(map(str, bounds)))


def _restore_legacy_page_size(
    edited: bytes, original: ET.Element, replacement: ET.Element, provenance: str
) -> None:
    # Earlier saves recorded a resize only in the editing snapshot. Preserve
    # native edits and never carry a snapshot into the merged document.
    if any(
        original.get(key) != replacement.get(key)
        for key in ("Width", "Height", "BoundingBox")
    ):
        return
    try:
        state = bound_snapshot_state(edited)
    except (ValueError, ArithmeticError, RecursionError):
        # Replacement has always accepted native pages without a usable snapshot.
        return
    if state is None or "cdxml_source" not in state:
        return
    source = ET.fromstring(state["cdxml_source"]["xml"])
    if source.get(PAGE_SOURCE_ATTRIBUTE) == provenance:
        apply_extracted_page_size(replacement, state)


def _page_attributes(root: ET.Element, digest: str, number: int) -> dict[str, str]:
    return {**root.attrib, PAGE_SOURCE_ATTRIBUTE: f"{digest}:{number}"}


def _reject_page_source(root: ET.Element, what: str) -> None:
    """A source document must not already carry page provenance.

    Splitting would replace it and a merged document would inherit it, so a
    page extracted by Chemvas is refused as a source rather than rewritten.
    """
    if PAGE_SOURCE_ATTRIBUTE in root.attrib:
        raise ValueError(
            f"{what} is a page Chemvas extracted from another document (it has "
            f"a {PAGE_SOURCE_ATTRIBUTE} attribute). Open it directly to edit it."
        )


def _take_page_source(edited_root: ET.Element, raw: bytes, index: int) -> str:
    """Remove the edited page's provenance after checking it names this page.

    The edit must come from page ``index`` of exactly ``raw``. An edit of an
    older version would silently revert later changes to that page.
    """
    number = index + 1
    value = edited_root.attrib.pop(PAGE_SOURCE_ATTRIBUTE, None)
    if value is None:
        raise ValueError(
            "Edited CDXML page does not record the document and page it was "
            f"extracted from. Extract page {number} again, edit that file, and "
            "replace with it. The document was not changed."
        )
    match = _PAGE_SOURCE.fullmatch(value)
    if match is None:
        raise ValueError(
            f"Edited CDXML page has an invalid {PAGE_SOURCE_ATTRIBUTE} attribute. "
            "The document was not changed."
        )
    if match[1] != hashlib.sha256(raw).hexdigest():
        raise ValueError(
            "Edited CDXML page was extracted from a different version of this "
            "document; replacing with it could undo newer changes. Extract "
            f"page {number} again from the current file. The document was not changed."
        )
    if int(match[2]) != number:
        raise ValueError(
            f"Edited CDXML page was extracted from page {match[2]}, not page "
            f"{number}. The document was not changed."
        )
    return value


def _parse_document(raw: bytes, what: str) -> ET.Element:
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"{what} exceeds the document byte limit.")
    try:
        text = raw.decode("utf-8-sig")
        # NUL is never legal XML. NUL-interleaved bytes are UTF-16 or UTF-32
        # that happen to decode as UTF-8; expat would detect and parse them in
        # that encoding, past text checks made on this decoded string.
        if "\x00" in text:
            raise ValueError(f"{what} is not a valid UTF-8 CDXML document.")
        reject_unsafe_cdxml_declarations(text)
        root = ET.fromstring(text)
    except UnsafeCdxmlDeclarationsError as exc:
        raise ValueError(
            "CDXML entity declarations and internal DTDs are not supported."
        ) from exc
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError(f"{what} is not a valid UTF-8 CDXML document.") from exc
    if root.tag != "CDXML":
        raise ValueError(f"{what} is not a CDXML document.")
    _reject_deep_nesting(root)
    pages = root.findall("page")
    if not pages:
        raise ValueError(f"{what} has no pages.")
    if sum(1 for _ in root.iter("page")) != len(pages):
        raise ValueError(f"{what} has a page nested inside another object.")
    return root


def _reject_deep_nesting(root: ET.Element) -> None:
    stack = [(root, 1)]
    while stack:
        element, depth = stack.pop()
        if depth > MAX_NESTING_DEPTH:
            raise ValueError("CDXML objects are nested too deeply.")
        stack.extend((child, depth + 1) for child in element)


def _serialize(root: ET.Element) -> bytes:
    data = cast("bytes", ET.tostring(root, encoding="utf-8"))
    # A parsed tree holds a carriage return only where the source had &#13;
    # (a literal one is normalized to a newline), but ElementTree writes it
    # back raw in text, which would reparse as a newline.
    return _DECLARATION + data.replace(b"\r", b"&#13;")


def _object_ids(element: ET.Element) -> Iterator[str]:
    for e in element.iter():
        identity = e.get("id")
        if identity and e.tag not in _UNNAMESPACED:
            yield identity


def _object_owners(root: ET.Element) -> dict[str, int | None]:
    """Map every object ID to its page index, or ``None`` for shared objects."""
    owners: dict[str, int | None] = {}
    if identity := root.get("id"):
        owners[identity] = None
    page_index = -1
    for child in root:
        owner: int | None = None
        if child.tag == "page":
            page_index += 1
            owner = page_index
        for identity in _object_ids(child):
            if identity in owners:
                raise ValueError("Duplicate native CDXML object IDs.")
            owners[identity] = owner
    return owners


def _reject_foreign_references(
    root: ET.Element, owners: Mapping[str, int | None]
) -> None:
    """A page may name its own objects and shared objects, nothing else."""
    page_index = -1
    for child in root:
        owner: int | None = None
        if child.tag == "page":
            page_index += 1
            owner = page_index
        for e in child.iter():
            for name, value in e.attrib.items():
                if name not in _REFERENCES:
                    continue
                for token in value.split():
                    target = owners.get(token)
                    if target is None or target == owner:
                        continue
                    where = "Shared" if owner is None else f"Page {owner + 1}"
                    raise ValueError(
                        f"{where} native {e.tag}.{name} references an object on "
                        f"page {target + 1}; CDXML pages must not reference each other."
                    )


def _same_tree(a: ET.Element, b: ET.Element) -> bool:
    """Structural equality ignoring formatting whitespace between elements."""
    stack = [(a, b)]
    while stack:
        left, right = stack.pop()
        if (
            left.tag != right.tag
            or left.attrib != right.attrib
            or (left.text or "").strip() != (right.text or "").strip()
            or len(left) != len(right)
        ):
            return False
        stack.extend(zip(left, right, strict=True))
    return True


def _same_content(a: ET.Element, b: ET.Element) -> bool:
    """Whether two pages hold the same objects, ignoring page attributes."""
    return len(a) == len(b) and all(
        _same_tree(left, right) for left, right in zip(a, b, strict=True)
    )


def _require_same_shared_objects(root: ET.Element, edited_root: ET.Element) -> None:
    def shared(element: ET.Element) -> list[ET.Element]:
        return [c for c in element if c.tag != "page" and c.tag not in _TABLES]

    before, after = shared(root), shared(edited_root)
    if len(before) != len(after) or not all(
        _same_tree(a, b) for a, b in zip(before, after, strict=True)
    ):
        raise ValueError(
            "Edited CDXML page changed document objects shared by all pages."
        )


def _single_table(root: ET.Element, tag: str) -> ET.Element | None:
    tables = root.findall(tag)
    if len(tables) > 1:
        raise ValueError(f"CDXML documents may contain only one {tag}.")
    return tables[0] if tables else None


def _insert_before_pages(root: ET.Element, table: ET.Element) -> None:
    first = next(i for i, child in enumerate(root) if child.tag == "page")
    root.insert(first, table)


def _merge_fonts(
    root: ET.Element, edited_root: ET.Element, siblings: list[ET.Element]
) -> None:
    """Keep every shared font as it was and append fonts the edit added."""
    current = _single_table(root, "fonttable")
    edited = _single_table(edited_root, "fonttable")
    if edited is None:
        if current is not None:
            raise ValueError("Edited CDXML page removed the shared font table.")
        return
    edited_fonts: dict[str, ET.Element] = {}
    for font in edited:
        identity = font.get("id")
        if font.tag != "font" or not identity or identity in edited_fonts:
            raise ValueError("Edited CDXML page has an invalid font table.")
        edited_fonts[identity] = font
    existing: dict[str | None, ET.Element] = (
        {} if current is None else {font.get("id"): font for font in current}
    )
    if current is not None and current.attrib != edited.attrib:
        raise ValueError("Edited CDXML page changed the shared font table.")
    for identity, font in existing.items():
        match = edited_fonts.get(identity) if identity else None
        if match is None or not _same_tree(font, match):
            raise ValueError(
                f"Edited CDXML page changed or removed shared font {identity!r}."
            )
    added = [font for key, font in edited_fonts.items() if key not in existing]
    if not added:
        return
    # A sibling naming a font ID the original table lacked would silently
    # change appearance once the edit's font with that ID is shared.
    referenced = {
        e.get(name)
        for sibling in siblings
        for e in sibling.iter()
        for name in _FONT_REFERENCES
    }
    if any(font.get("id") in referenced for font in added):
        raise ValueError(
            "Edited CDXML page added a font whose ID another page already uses."
        )
    if current is None:
        _insert_before_pages(root, deepcopy(edited))
    else:
        current.extend(deepcopy(font) for font in added)


def _rgb(color: ET.Element) -> tuple[float, ...] | None:
    try:
        return tuple(float(color.get(channel, "")) for channel in ("r", "g", "b"))
    except ValueError:
        return None


def _merge_colors(
    root: ET.Element, edited_root: ET.Element, siblings: list[ET.Element]
) -> None:
    """Existing color indices stay fixed; only appended colors are merged."""
    current = _single_table(root, "colortable")
    edited = _single_table(edited_root, "colortable")
    if edited is None:
        if current is not None:
            raise ValueError("Edited CDXML page removed the shared color table.")
        return
    colors = list(edited)
    if any(color.tag != "color" for color in colors):
        raise ValueError("Edited CDXML page has an invalid color table.")
    if current is None:
        # A new table must begin with the implicit white/black defaults that
        # other pages' indices 2 and 3 resolve to without a table.
        if (
            len(colors) < 2
            or _rgb(colors[0]) != (1.0, 1.0, 1.0)
            or _rgb(colors[1]) != (0.0, 0.0, 0.0)
        ):
            raise ValueError(
                "Edited CDXML page added a color table that changes other pages' default colors."
            )
        _require_unused_color_indices(siblings, 3, len(colors) + 1)
        _insert_before_pages(root, deepcopy(edited))
        return
    existing = list(current)
    if (
        current.attrib != edited.attrib
        or len(colors) < len(existing)
        or not all(_same_tree(a, b) for a, b in zip(existing, colors, strict=False))
    ):
        raise ValueError(
            "Edited CDXML page changed or reordered shared colors; existing color indices must not change."
        )
    _require_unused_color_indices(siblings, len(existing) + 1, len(colors) + 1)
    current.extend(deepcopy(color) for color in colors[len(existing) :])


def _require_unused_color_indices(
    siblings: list[ET.Element], defined: int, merged: int
) -> None:
    """Another page naming an undefined index must not acquire an added color."""
    if merged <= defined:
        return
    for sibling in siblings:
        for e in sibling.iter():
            for name in _COLOR_REFERENCES:
                value = e.get(name, "")
                if (
                    value.isascii()
                    and value.isdigit()
                    and defined < int(value) <= merged
                ):
                    raise ValueError(
                        f"Edited CDXML page added color index {value}, which "
                        "another page already uses. The document was not changed."
                    )


def _renumber_added_ids(
    page: ET.Element,
    other_pages: list[ET.Element],
    owners: Mapping[str, int | None],
    index: int,
    *,
    identified: bool,
) -> None:
    """Give added objects that collide with another page fresh IDs.

    Retained IDs are never changed. Renumbering happens only when every
    attribute that could mention a colliding ID is one this module rewrites.
    """
    edited_ids = list(_object_ids(page))
    if len(set(edited_ids)) != len(edited_ids):
        raise ValueError("Duplicate native CDXML object IDs in the edited page.")
    collisions = [key for key in edited_ids if key in owners and owners[key] != index]
    if not collisions:
        return
    # Provenance already names this page, so a complete redraw may legitimately
    # allocate IDs another page owns. Only a page without a page ID that keeps
    # none of its objects and is a copy of another page's content is refused.
    if (
        not identified
        and not any(owners.get(key) == index for key in edited_ids)
        and index in owners.values()
        and any(_same_content(page, other) for other in other_pages)
    ):
        raise ValueError(
            f"Edited CDXML page does not derive from page {index + 1}. The document was not changed."
        )
    allocated = max(
        (
            int(key)
            for key in chain(owners, edited_ids)
            if key.isascii() and key.isdigit()
        ),
        default=0,
    )
    mapping: dict[str, str] = {}
    for key in collisions:
        allocated += 1
        mapping[key] = str(allocated)
    for e in page.iter():
        for name, value in e.attrib.items():
            if (
                name != "id"
                and name not in _REFERENCES
                and name.endswith(_REFERENCE_LIKE_SUFFIXES)
                and not mapping.keys().isdisjoint(value.split())
            ):
                raise ValueError(
                    f"Cannot renumber a new object that collides with another page: native "
                    f"{e.tag}.{name} may reference it. The document was not changed."
                )
    for e in page.iter():
        identity = e.get("id")
        if identity is not None and identity in mapping and e.tag not in _UNNAMESPACED:
            e.set("id", mapping[identity])
        for name in _REFERENCES.intersection(e.attrib):
            tokens = e.attrib[name].split()
            if not mapping.keys().isdisjoint(tokens):
                e.set(name, " ".join(mapping.get(token, token) for token in tokens))


__all__ = [
    "MAX_NESTING_DEPTH",
    "MAX_PAGES",
    "PAGE_SOURCE_ATTRIBUTE",
    "apply_extracted_page_size",
    "replace_page",
    "split_pages",
]

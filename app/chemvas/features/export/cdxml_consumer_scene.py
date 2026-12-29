"""CDXML parsing, identity, inherited properties and shared object matching."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import TYPE_CHECKING

from chemvas.domain.document.cdxml_source import (
    UnsafeCdxmlDeclarationsError,
    reject_unsafe_cdxml_declarations,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

RunStyle = tuple[str, float, int, tuple[float, ...]]

PAIRED_TAGS = ("fragment", "n", "b", "group", "graphic", "curve", "embeddedobject")
_OBJECT_TAGS = {*PAIRED_TAGS, "page", "arrow", "t", "objecttag"}
_SUPPORTED = _OBJECT_TAGS | {"fonttable", "font", "colortable", "color", "s"}
COORDINATE_TOLERANCE_PT = 0.02


def numbers(value: str, count: int, *, context: str = "consumer") -> tuple[float, ...]:
    return number_fields(value.split(), count, context=context)


def number_fields(
    fields: list[str], count: int | None = None, *, context: str = "consumer"
) -> tuple[float, ...]:
    """Parse finite coordinates, optionally enforcing a fixed field count."""
    try:
        result = tuple(map(float, fields))
    except ValueError as exc:
        raise ValueError(f"CDXML {context} geometry must be numeric") from exc
    if (count is not None and len(result) != count) or not all(
        map(math.isfinite, result)
    ):
        raise ValueError(f"CDXML {context} geometry must be finite")
    return result


def parse_consumer_xml(raw: bytes) -> ET.Element:
    try:
        text = raw.decode("utf-8-sig")
        try:
            reject_unsafe_cdxml_declarations(text)
        except UnsafeCdxmlDeclarationsError as exc:
            raise ValueError(
                "CDXML consumer reference must not declare entities"
            ) from exc
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("CDXML consumer reference is not UTF-8 CDXML") from exc
    if root.tag != "CDXML" or len(root.findall("page")) != 1:
        raise ValueError("CDXML consumer reference requires one page")
    return root


def _compare_points(a: str, b: str, count: int, field: str) -> None:
    # Identical text still needs numeric, arity and finiteness checks.
    original = numbers(a, count)
    if a != b:
        _compare_coordinates(original, numbers(b, count), field)


def _compare_coordinates(
    a: tuple[float, ...], b: tuple[float, ...], field: str
) -> None:
    if any(abs(x - y) > COORDINATE_TOLERANCE_PT for x, y in zip(a, b, strict=True)):
        raise ValueError(f"CDXML consumer reference changed {field}")


def _validate_object_ids(root: ET.Element) -> set[str]:
    """Record present object types, including anonymous objects, in the ID pass."""
    present: set[str] = set()
    seen: set[str] = set()
    for item in root.iter():
        if item.tag not in _OBJECT_TAGS:
            continue
        present.add(item.tag)
        identity = item.get("id")
        if identity is None:
            continue
        if identity in seen:
            raise ValueError("CDXML consumer reference has duplicate object IDs")
        seen.add(identity)
    return present


@dataclass
class _Scene:
    root: ET.Element

    def __post_init__(self) -> None:
        self.parents = {
            child: parent for parent in self.root.iter() for child in parent
        }
        self._texts: dict[tuple[str, ...], ET.Element] | None = None
        self._artwork: dict[str, dict[tuple[str, ...], ET.Element]] = {}
        self._owner_paths: dict[ET.Element, tuple[str, ...]] = {}
        self._sibling_indices: dict[ET.Element, int] = {}
        self._incident: dict[ET.Element, dict[str | None, list[ET.Element]]] = {}
        self._scalars: dict[str, float] = {}
        self._inherited: dict[ET.Element, dict[str, str | None]] = {}
        self._object_tags = _validate_object_ids(self.root)
        self.fonts: dict[str, str] = {}
        for font in self.root.findall("./fonttable/font"):
            identity, name = font.get("id", ""), font.get("name", "")
            if not identity or not name or identity in self.fonts:
                raise ValueError("CDXML reference has an invalid font table")
            self.fonts[identity] = name
        self.colors = self.root.findall("./colortable/color")
        self._palette: dict[int, tuple[float, ...]] = {
            0: (0.0, 0.0, 0.0),
            1: (1.0, 1.0, 1.0),
        }
        if self.root.find("./colortable") is None:
            # An omitted table supplies standard colors. An empty one does not.
            self._palette.update({2: self._palette[1], 3: self._palette[0]})

    def scalar(self, raw: str) -> float:
        """Reuse validated widths and font sizes within this document."""
        value = self._scalars.get(raw)
        if value is None:
            value = numbers(raw, 1)[0]
            self._scalars[raw] = value
        return value

    def inherited(self, item: ET.Element, key: str, default: str) -> str:
        if key in item.attrib:
            return item.attrib[key]
        parent = self.parents.get(item)
        if parent is None:
            return default
        # Siblings share the inherited value, but callers may use different
        # defaults. Keep a missing attribute distinct from an explicit empty one.
        values = self._inherited.get(parent)
        if values is not None and key in values:
            value = values[key]
            return default if value is None else value
        current: ET.Element | None = parent
        while current is not None and key not in current.attrib:
            current = self.parents.get(current)
        value = current.attrib[key] if current is not None else None
        if len(parent) > 1:
            self._inherited.setdefault(parent, {})[key] = value
        return default if value is None else value

    def _color_reference(self, item: ET.Element, attribute: str) -> str:
        explicit = item.get(attribute)
        if explicit is not None:
            return explicit
        if attribute == "color" and item.tag == "s":
            parent = self.parents.get(item)
            if parent is not None and parent.tag == "t":
                owner = self.parents.get(parent)
                if owner is not None and owner.tag == "objecttag":
                    # Object tag text defaults to black even on a colored atom.
                    return parent.get("color", "3")
        default = "2" if attribute == "bgcolor" else "3"
        return self.inherited(item, attribute, default)

    def color(self, item: ET.Element, attribute: str = "color") -> tuple[float, ...]:
        try:
            index = int(self._color_reference(item, attribute))
        except ValueError as exc:
            raise ValueError("CDXML reference has an invalid color") from exc
        if index < 0:
            raise ValueError("CDXML reference has an invalid color")
        cached = self._palette.get(index)
        if cached is not None:
            return cached
        # Resolve only referenced rows so unused colors cannot fail validation.
        try:
            row = self.colors[index - 2]
        except IndexError as exc:
            raise ValueError("CDXML reference has an undefined color") from exc
        components = numbers(" ".join(row.get(k, "") for k in ("r", "g", "b")), 3)
        if any(not 0 <= value <= 1 for value in components):
            raise ValueError("CDXML reference color components must be within 0..1")
        self._palette[index] = components
        return components

    def alignment(self, text: ET.Element) -> str:
        atom_label = self.parents[text].tag == "n"
        key = "LabelJustification" if atom_label else "CaptionJustification"
        preferred = self.inherited(text, key, "")
        if preferred:
            return preferred
        return self.inherited(text, "Justification", "Auto" if atom_label else "Left")

    def incident_bonds(self, node: ET.Element) -> Sequence[ET.Element]:
        """Index direct bonds only when a hydrogen comparison needs this fragment."""
        parent = self.parents[node]
        if parent not in self._incident:
            by_id: dict[str | None, list[ET.Element]] = {}
            for bond in parent.iterfind("b"):
                begin, end = bond.get("B"), bond.get("E")
                by_id.setdefault(begin, []).append(bond)
                if end != begin:
                    by_id.setdefault(end, []).append(bond)
            self._incident[parent] = by_id
        return self._incident[parent].get(node.get("id"), ())

    def objects(self, tag: str) -> Mapping[tuple[str, ...], ET.Element]:
        if tag in _OBJECT_TAGS and tag not in self._object_tags:
            return {}
        if tag in self._artwork:
            return self._artwork[tag]
        result: dict[tuple[str, ...], ET.Element] = {}
        # Scene construction already checked IDs across all object types.
        for item in self.root.iter(tag):
            identity = item.get("id", "")
            # Chemvas working documents embed PNG previews without an ID.
            # Their owner and sibling index identify the exact payload to compare.
            if tag == "embeddedobject" and "id" not in item.attrib:
                result[self.path(item)] = item
                continue
            if not identity:
                raise ValueError(
                    "CDXML consumer reference has duplicate or missing IDs"
                )
            result[self.path(item)] = item
        # Alias, inventory and paint-order checks reuse the same artwork.
        # Keep single-use molecular inventories local to their comparison.
        if tag in {"arrow", "graphic"}:
            self._artwork[tag] = result
        return result

    def path(self, item: ET.Element) -> tuple[str, ...]:
        if item.tag == "CDXML":
            return ("CDXML",)
        if item.tag == "page":
            return ("page",)
        if item.tag == "fragment" and self.parents[item].tag == "n":
            parent = self.parents[item]
            if len(parent.findall("fragment")) != 1:
                raise ValueError("CDXML reference has ambiguous fragment ownership")
            # Native SaveAs renumbers a node's definition fragment, retaining
            # its owner, atom/bond IDs and ordered connection ports.
            return (*self.path(parent), "fragment[0]")
        # ChemDraw drops IDs on atom-label text and attached object tags.
        # Anchor their full relative paths at the owning persistent object.
        if item.tag not in {"t", "objecttag"}:
            identity = item.get("id")
            if identity:
                return (item.tag, identity)
        parent = self.parents[item]
        # Only anonymous or owner-relative paths need sibling positions.
        # Index matching siblings together on the first such lookup.
        if item not in self._sibling_indices:
            for position, sibling in enumerate(parent.findall(item.tag)):
                self._sibling_indices[sibling] = position
        index = self._sibling_indices[item]
        return (*self.path(parent), f"{item.tag}[{index}]")

    def owner(self, item: ET.Element) -> tuple[str, ...]:
        parent = self.parents[item]
        if len(parent) == 1:
            return self.path(parent)
        # Sibling nodes and bonds share the same validated fragment path.
        path = self._owner_paths.get(parent)
        if path is None:
            path = self.path(parent)
            self._owner_paths[parent] = path
        return path

    def texts(self) -> Mapping[tuple[str, ...], ET.Element]:
        """Share the validated text inventory across font and color checks."""
        if "t" not in self._object_tags:
            return {}
        if self._texts is not None:
            return self._texts
        result: dict[tuple[str, ...], ET.Element] = {}
        for item in self.root.iter("t"):
            parent = self.parents[item]
            key = (
                ("caption", item.attrib["id"])
                if parent.tag == "page" and "id" in item.attrib
                else self.path(item)
            )
            if key in result:
                raise ValueError("CDXML consumer reference has duplicate text paths")
            result[key] = item
        self._texts = result
        return result

    def style_spans(self, runs: list[ET.Element]) -> list[tuple[int, RunStyle]]:
        """Validate every run, retaining exclusive end offsets for nonempty runs."""
        result: list[tuple[int, RunStyle]] = []
        end = 0
        for run in runs:
            identity = run.get("font", "")
            font = self.fonts.get(identity)
            if font is None:
                raise ValueError("CDXML consumer reference has an undefined font ID")
            size = self.scalar(run.get("size", ""))
            if size <= 0:
                raise ValueError("CDXML consumer font size must be positive")
            try:
                face = int(run.get("face", "0"))
            except ValueError as exc:
                raise ValueError("CDXML consumer text face is invalid") from exc
            style = (font, size, face, self.color(run))
            if run.text:
                end += len(run.text)
                result.append((end, style))
        return result


def compare_layout_properties(
    source: _Scene, x: ET.Element, measured: _Scene, y: ET.Element
) -> None:
    """Compare the effective values, including overrides added by the consumer."""
    if source.inherited(x, "Visible", "yes") != measured.inherited(y, "Visible", "yes"):
        raise ValueError("CDXML consumer reference changed visibility")
    if x.tag == "t":
        for key in ("LineHeight", "CaptionLineHeight"):
            if source.inherited(x, key, "") != measured.inherited(y, key, ""):
                raise ValueError(
                    f"CDXML consumer reference changed text line spacing ({key})"
                )
        return
    for key in ("LineWidth", "BoldWidth", "MarginWidth"):
        old = source.inherited(x, key, "")
        new = measured.inherited(y, key, "")
        if not old and not new:
            continue
        if not old or not new:
            raise ValueError(
                f"CDXML consumer reference changed object stroke size ({key})"
            )
        _compare_points(old, new, 1, f"object stroke size ({key})")


def _same_color(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    # Palette components are already finite and bounded. Only distinct
    # representations need comparison at the consumer's eight-bit precision.
    if a == b:
        return True
    return all(round(x * 255) == round(y * 255) for x, y in zip(a, b, strict=True))


def validate_records(scene: _Scene) -> None:
    for item in scene.root.iter():
        if item is scene.root:
            continue
        if item.tag not in _SUPPORTED:
            raise ValueError(
                f"CDXML consumer reference has unsupported record {item.tag}"
            )
        if item.tag == "page" and scene.parents[item] is not scene.root:
            raise ValueError("CDXML consumer reference has a nested page")
        if item.tag == "s" and scene.parents[item].tag != "t":
            raise ValueError("CDXML consumer reference has an unowned text run")


def object_pairs(
    source: _Scene,
    measured: _Scene,
    tag: str,
    old_aliases: dict[str, ET.Element],
    new_aliases: dict[str, ET.Element],
) -> Iterator[tuple[ET.Element, ET.Element]]:
    before, after = source.objects(tag), measured.objects(tag)
    if tag == "graphic" and old_aliases:
        before = {k: v for k, v in before.items() if v.get("id") not in old_aliases}
    if tag == "graphic" and new_aliases:
        after = {k: v for k, v in after.items() if v.get("id") not in new_aliases}
    if before.keys() != after.keys():
        raise ValueError(f"CDXML consumer reference changed object inventory ({tag})")
    for key, item in before.items():
        other = after[key]
        if source.owner(item) != measured.owner(other):
            raise ValueError("CDXML consumer reference changed object ownership")
        attributes = (
            ("color", "bgcolor") if tag in {"curve", "embeddedobject"} else ("color",)
        )
        for attribute in attributes:
            # PNG previews carry their own pixels and can have an empty palette.
            if tag == "embeddedobject" and all(
                scene.inherited(obj, attribute, "") == ""
                for scene, obj in ((source, item), (measured, other))
            ):
                continue
            if not _same_color(
                source.color(item, attribute), measured.color(other, attribute)
            ):
                raise ValueError(
                    f"CDXML consumer reference changed object color ({attribute})"
                )
        yield item, other

"""Native CDXML document ownership and editing projections.

A projection is never the source of truth for an untouched native object. The
original XML, including nested fragments and reaction references, travels with
its projection through native document saves and recovery.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from copy import deepcopy
from functools import cached_property
from html import escape
from itertools import chain
from typing import TYPE_CHECKING, Any, NoReturn

from chemvas.domain.document import CANVAS_FILE_VERSION, build_document_payload
from chemvas.domain.document.bond_compatibility import DEFAULT_BOND_STYLE_BY_ORDER
from chemvas.domain.document.cdxml_source import (
    native_bond_key,
    native_objects_with_ids,
    parse_native_xml,
)
from chemvas.domain.document.sheet import MIN_SHEET_MM
from chemvas.domain.elements import element_symbol
from chemvas.features.cdxml_graphics import ChemistryGeometry
from chemvas.features.cdxml_reference_policy import REFERENCE_KEYS
from chemvas.features.document_composition import compose_document_state
from chemvas.features.rendering import style_for_recorded_double_position

if TYPE_CHECKING:
    from collections.abc import Mapping

# Connectivity is projected to ordinary editable strokes. The original
# order string remains authoritative for native display and serialization.
SPECIAL_BOND_STYLES = {
    "dative": "single",
    "hydrogen": "dotted",
    "any": "dotted",
    "1 2": "dotted",
    "1 1.5": "dotted",
    "2 1.5": "dotted",
    "5": "dotted",
}

_SUPERSCRIPT_DIGITS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


def _css_string_literal(value: str) -> str:
    """Return ``value`` as a single-quoted CSS string literal.

    Qt's HTML subset discards an entire ``style`` declaration list when an
    unquoted ``font-family`` token starts with ``.`` (for example macOS
    ``.AppleSystemUIFont``). Quoting keeps family, color, and size together.
    Backslash and quote are escaped so ordinary ASCII, spaces, Unicode,
    quotes, and backslashes cannot break out of the CSS string or the HTML
    ``style`` attribute once the declaration is HTML-escaped.
    """
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _native_id_summary(root: ET.Element) -> tuple[int, bool]:
    """Return the next numeric object ID and whether any object IDs collide."""
    seen: set[str] = set()
    highest = 0
    duplicates = False
    for identity, _ in native_objects_with_ids(root):
        if not identity:
            continue
        if identity in seen:
            duplicates = True
        seen.add(identity)
        if identity.isdigit():
            highest = max(highest, int(identity))
    return highest + 1, duplicates


def _separate_graph_ids(page: ET.Element, next_id: int) -> None:
    """Handle graph writers numbering nodes and bonds in separate namespaces.

    Only a single flat fragment with typed references is unambiguous. Keep
    bond IDs (including BondOrdering) and change just node IDs and B/E.
    """
    if len(page) != 1 or page[0].tag != "fragment":
        return
    fragment = page[0]
    if any(key in e.attrib for e in (page, fragment) for key in REFERENCE_KEYS):
        return
    allowed = {
        "n": {
            "id",
            "p",
            "Element",
            "NumHydrogens",
            "Geometry",
            "AS",
            "BondOrdering",
            "Z",
        },
        "b": {"id", "B", "E", "Order", "Display", "Z"},
    }
    if any(
        len(e) or e.tag not in allowed or e.attrib.keys() - allowed[e.tag]
        for e in fragment
    ):
        return
    nodes = fragment.findall("n")
    bonds = fragment.findall("b")
    node_ids = {e.get("id") for e in nodes}
    bond_ids = {e.get("id") for e in bonds}
    if (
        len(node_ids) != len(nodes)
        or len(bond_ids) != len(bonds)
        or None in node_ids
        or None in bond_ids
        or any(b.get(k) not in node_ids for b in bonds for k in ("B", "E"))
    ):
        return
    replacements = {}
    for node in nodes:
        identity = node.attrib["id"]
        if identity in bond_ids:
            replacements[identity] = str(next_id)
            node.set("id", str(next_id))
            next_id += 1
    for bond in bonds:
        for key in ("B", "E"):
            if bond.attrib[key] in replacements:
                bond.set(key, replacements[bond.attrib[key]])


class PreservingImporter:
    def __init__(self, xml: str):
        root = parse_native_xml(xml)
        self.root = root
        self.parents = {c: p for p in root.iter() for c in p}
        page = root.find("page")
        assert page is not None
        self.page = page
        known = {
            "CDXML",
            "page",
            "fonttable",
            "font",
            "colortable",
            "color",
            "group",
            "fragment",
            "n",
            "b",
            "t",
            "s",
            "graphic",
            "arrow",
            "curve",
            "scheme",
            "step",
            "represent",
            "objecttag",
            "bracketedgroup",
            "bracketattachment",
            "crossingbond",
            "ColoredMolecularArea",
            "embeddedobject",
            "annotation",
            # ChemDraw's computed formula/weight link. Its visible text is an
            # ordinary caption; the link itself is preserved metadata only.
            "chemicalproperty",
        }
        for e in root.iter():
            if e.tag not in known:
                self.unsupported(e, "unrecognized native object")
        next_id, duplicates = _native_id_summary(root)
        if duplicates:
            _separate_graph_ids(self.page, next_id)
            next_id, duplicates = _native_id_summary(root)
            if duplicates:
                raise ValueError("Duplicate native CDXML object IDs.")
        # Text inside an object tag can be visible without a native ID. Give
        # such objects a stable ID in the owned XML, never in the input file.
        for e in root.iter():
            if e.tag in {
                "t",
                "graphic",
                "arrow",
                "curve",
                "ColoredMolecularArea",
                "embeddedobject",
            } and not e.get("id"):
                e.set("id", str(next_id))
                next_id += 1
        bounds = self.page.get("BoundingBox", "0 0 842 595").split()
        if len(bounds) != 4:
            self.unsupported(self.page, "page bounds")
        left, top, right, bottom = [self.number(v, self.page) for v in bounds]
        width = self.number(self.page.get("Width", str(right - left)), self.page)
        height = self.number(self.page.get("Height", str(bottom - top)), self.page)
        if width <= 0 or height <= 0:
            raise ValueError("Invalid CDXML page size.")
        self.offset = (left + width / 2, top + height / 2)
        # The native page stays as exported. The editable sheet is centered on
        # that page and cannot be smaller than the user-sheet minimum.
        self.sheet_mm = [
            max(MIN_SHEET_MM, width * 25.4 / 72),
            max(MIN_SHEET_MM, height * 25.4 / 72),
        ]
        # Reserved 0/1 are absolute black/white. Table entries start at 2;
        # only an absent table supplies the implicit white/black 2/3 pair.
        self.colors = ["#000000", "#ffffff"]
        if root.find("colortable") is None:
            self.colors.extend(["#ffffff", "#000000"])
        for e in root.findall("./colortable/color"):
            rgb = [self.number(e.get(k, ""), e) for k in ("r", "g", "b")]
            if any(not 0 <= v <= 1 for v in rgb):
                raise ValueError("Invalid CDXML color.")
            self.colors.append("#" + "".join(f"{round(v * 255):02x}" for v in rgb))
        self.fonts = {
            e.get("id"): e.get("name", "Arial")
            for e in root.findall("./fonttable/font")
        }
        self.caption_font = self.fonts.get(root.get("CaptionFont"), "Arial")
        self.nodes = [e for e in self.page.iter("n") if not self.has_ancestor(e, "n")]
        self.node_ids = {e.get("id"): i for i, e in enumerate(self.nodes)}
        if None in self.node_ids:
            raise ValueError("Native atoms require IDs.")
        self.native_bonds = [
            e for e in self.page.iter("b") if not self.has_ancestor(e, "n")
        ]
        # Endpoints identify the atoms, but the editor also needs a stable
        # native ID for each editable bond. Leave nested definitions alone.
        unbound = [bond for bond in self.native_bonds if not bond.get("id")]
        if unbound:
            # Never make a dangling reference point at an unrelated bond.
            referenced = {
                value
                for element in root.iter()
                for key, text in element.items()
                if key in REFERENCE_KEYS
                for value in text.split()
            }
            for bond in unbound:
                while str(next_id) in referenced:
                    next_id += 1
                bond.set("id", str(next_id))
                next_id += 1

    @cached_property
    def chemistry_geometry(self) -> ChemistryGeometry:
        return ChemistryGeometry(self)

    @cached_property
    def minimum_chemistry_z(self) -> float:
        """Lowest native rank for editable arrows in this import snapshot."""
        return min(
            self.number(element.get("Z", "0"), element)
            for element in chain(self.nodes, self.native_bonds)
        )

    @staticmethod
    def unsupported(e: ET.Element, reason: str) -> NoReturn:
        raise ValueError(
            f"Unsupported CDXML {e.tag} #{e.get('id', '?')}: {reason}. No document was opened or overwritten."
        )

    def number(self, value: str, e: ET.Element) -> float:
        try:
            n = float(value)
        except ValueError as exc:
            raise ValueError(f"Invalid CDXML number on {e.tag}") from exc
        if not math.isfinite(n) or abs(n) > 1_000_000:
            raise ValueError(f"CDXML number out of range on {e.tag}")
        return n

    def inherited(self, e: ET.Element, key: str, default: str) -> str:
        current: ET.Element | None = e
        while current is not None:
            if key in current.attrib:
                return current.attrib[key]
            current = self.parents.get(current)
        return default

    def color(self, e: ET.Element, attribute: str = "color", default: str = "3") -> str:
        index = int(self.inherited(e, attribute, default))
        if index >= len(self.colors) or index < 0:
            raise ValueError("CDXML references a missing color")
        return self.colors[index]

    def point(self, value: str, e: ET.Element, count: int = 2) -> list[float]:
        values = [self.number(x, e) for x in value.split()]
        if len(values) != count or (count == 3 and values[2] != 0):
            self.unsupported(e, "invalid or three-dimensional position")
        return [values[0] - self.offset[0], values[1] - self.offset[1]]

    def has_ancestor(self, e: ET.Element, tag: str) -> bool:
        p = self.parents.get(e)
        while p is not None:
            if p.tag == tag:
                return True
            p = self.parents.get(p)
        return False

    def _atom_state(self, e: ET.Element) -> dict[str, Any]:
        text = e.find("t")
        label = ""
        if text is not None:
            runs = text.findall("s")
            # Only run content belongs to the label; pretty-printing between
            # runs must not change its identity or disable native typography.
            # Keep the existing fallback for legacy unstyled text objects.
            label = "".join(
                (run.text or "" for run in runs) if runs else text.itertext()
            ).strip()
        z = int(e.get("Element", "6"))
        element = element_symbol(z)
        if element is None:
            self.unsupported(e, "atomic number")
        kind = e.get("NodeType", "Element")
        if kind not in {
            "Element",
            "Fragment",
            "Nickname",
            "GenericNickname",
            "Unspecified",
            "ElementList",
            "LinkNode",
            "AnonymousAlternativeGroup",
            "VariableAttachment",
            "MultiAttachment",
        }:
            self.unsupported(e, "unsupported visible node type")
        if kind in {"MultiAttachment", "VariableAttachment"}:
            attachments = e.get("Attachments", "").split()
            if not attachments or any(ref not in self.node_ids for ref in attachments):
                self.unsupported(e, "attachment references missing atom")
            label = label or ("•" if kind == "MultiAttachment" else "◇")
        symbol = label or element
        # An omitted Element defaults to carbon. Preserve explicit fallback
        # labels on such nodes and leave the original XML runs untouched.
        mass = e.get("Isotope", "").lstrip("0")
        if (
            kind == "Element"
            and ("Element" in e.attrib or not label)
            and symbol == element
            and e.find("fragment") is None
            and mass.isascii()
            and mass.isdecimal()
        ):
            symbol = mass.translate(_SUPERSCRIPT_DIGITS) + element
        if kind != "Element" and not label:
            self.unsupported(e, "missing contracted node label")
        x, y = self.point(e.get("p", ""), e)
        # Native labels/charge marks already specify appearance. Preserve the
        # underlying charge and radical in XML; separate represented graphics
        # are imported below at their exact native location.
        return dict(
            element=symbol,
            x=x,
            y=y,
            color=self.color(e),
            explicit_label=bool(label),
        )

    def bond(self, e: ET.Element) -> dict[str, Any]:
        if e.get("B") not in self.node_ids or e.get("E") not in self.node_ids:
            raise ValueError("Native bond references missing visible atom.")
        native_order = e.get("Order", "1")
        orders = {"1": 1, "2": 2, "3": 3, "1.5": 2, "2.5": 3}
        # Keep the full chemical order in the retained source. The editor
        # uses a supported stroke and integer connectivity for its projection.
        if native_order in SPECIAL_BOND_STYLES:
            orders[native_order] = 1
        if native_order not in orders:
            self.unsupported(e, "bond order")
        order = orders[native_order]
        display = e.get("Display", "Solid")
        styles: dict[str, Mapping[int, str]] = {
            "Solid": DEFAULT_BOND_STYLE_BY_ORDER,
            "WedgeBegin": {1: "wedge"},
            "WedgeEnd": {1: "wedge"},
            "WedgedHashBegin": {1: "hash"},
            "WedgedHashEnd": {1: "hash"},
            "Hash": {1: "hash_plain"},
            "Wavy": {1: "wavy", 2: "double_either"},
            "Dash": {1: "dotted", 2: "dotted_double"},
            "Bold": {1: "bold_in", 2: "bold_center", 3: "bold_in"},
        }
        if native_order in {"1.5", "2.5"} and display in {
            "WedgeBegin",
            "WedgeEnd",
            "WedgedHashBegin",
            "WedgedHashEnd",
        }:
            order = 1
        style = styles.get(display, {}).get(order)
        if style is None:
            self.unsupported(e, "bond display")
        # Fractional native orders remain exact in the source, independently
        # of the integer editor graph used to draw and manipulate the bond.
        if native_order == "1.5" and display == "Solid":
            style = "dotted_double"
        if native_order == "2.5" and display == "Solid":
            style = "triple"
        style = SPECIAL_BOND_STYLES.get(native_order, style)
        a, b = self.node_ids[e.get("B")], self.node_ids[e.get("E")]
        if display.endswith("End"):
            a, b = b, a
        # Resolve the family after fractional-order normalization. A solid
        # native 1.5 also uses dotted double placement in the editor.
        if order == 2:
            family = {
                "bold_center": "bold",
                "dotted_double": "dotted",
                "double": "plain",
            }.get(style)
            if family:
                style = (
                    style_for_recorded_double_position(family, e.get("DoublePosition"))
                    or style
                )
        return dict(a=a, b=b, order=order, style=style, color=self.color(e))

    def caption(self, e: ET.Element) -> dict[str, Any]:
        x, y = self.point(e.get("p", ""), e)
        bbox = e.get("BoundingBox", "").split()
        if len(bbox) == 4:
            x, y = self.point(" ".join(bbox[:2]), e)
        pieces = []
        plain = []
        for run in e.findall("s"):
            text = run.text or ""
            plain.append(text)
            size = self.number(run.get("size", self.root.get("CaptionSize", "12")), run)
            if not 0 < size <= 1000:
                self.unsupported(run, "caption size")
            face = int(run.get("face", "0"))
            family = self.fonts.get(run.get("font"), self.caption_font)
            css = [
                f"font-family: {_css_string_literal(family)}",
                # Keep the fractional point size in Qt's editable HTML. Native
                # caption layout supplies the points-to-scene conversion.
                f"font-size: {size}pt",
                f"color: {self.color(run)}",
                f"font-weight:{700 if face & 1 else 400}",
                f"font-style:{'italic' if face & 2 else 'normal'}",
            ]
            if face & 4:
                css.append("text-decoration:underline")
            # 96 means chemical text with automatic baseline formatting.
            if face & 0x60 == 0x20:
                css.append("vertical-align:sub")
            elif face & 0x60 == 0x40:
                css.append("vertical-align:super")
            pieces.append(
                f'<span style="{escape(";".join(css), quote=True)}">'
                + escape(text).replace("\n", "<br/>")
                + "</span>"
            )
        align = e.get(
            "Justification", self.root.get("CaptionJustification", "Left")
        ).lower()
        if align not in {"left", "center", "right", "justify"}:
            align = "left"
        return dict(
            x=x,
            y=y,
            text="".join(plain),
            html=f'<p style="margin-top:0;margin-bottom:0;text-align:{align}">'
            + "".join(pieces)
            + "</p>",
        )

    def state(self) -> dict[str, Any]:
        from chemvas.features.cdxml_editable_arrows import editable_arrow
        from chemvas.features.cdxml_editable_shapes import (
            editable_outlined_rectangle,
            editable_shape,
        )
        from chemvas.features.cdxml_graphics import graphic_image

        atoms = {i: self._atom_state(e) for i, e in enumerate(self.nodes)}
        bonds = [self.bond(e) for e in self.native_bonds]
        state = compose_document_state(
            dict(
                format="chemvas-document-composition",
                version=2,
                atoms=[],
                bonds=[],
                settings={
                    "sheet_size": "Custom",
                    "sheet_custom_size_mm": self.sheet_mm,
                    "text_font_family": self.caption_font,
                    "text_font_size": int(float(self.root.get("LabelSize", "10"))),
                    "bond_length_px": self.number(
                        self.root.get("BondLength", "20"), self.root
                    ),
                },
            )
        )
        state["model"] = {
            "atoms": atoms,
            "bonds": bonds,
            "next_atom_id": len(atoms),
        }
        bindings: dict[str, list[str | None]] = {
            "notes": [],
            "images": [],
            "arrows": [],
            "shapes": [],
        }
        state["images"] = []
        fallback_targets = {
            target
            for graphic in self.page.iter("graphic")
            if (target := graphic.get("SupersededBy"))
        }
        for e in self.page.iter():
            if self.has_ancestor(e, "n"):
                continue
            if e.tag == "t" and self.inherited(e, "Visible", "yes") != "no":
                state["notes"].append(self.caption(e))
                bindings["notes"].append(e.get("id"))
            elif e.tag == "embeddedobject":
                from chemvas.features.cdxml_graphics import embedded_image

                state["images"].append(embedded_image(self, e))
                bindings["images"].append(e.get("id"))
            elif e.tag in {"graphic", "arrow", "curve", "ColoredMolecularArea"}:
                if e.get("SupersededBy"):
                    continue
                arrow = editable_arrow(self, e)
                if arrow is not None:
                    state["arrows"].append(arrow)
                    bindings["arrows"].append(e.get("id"))
                    continue
                # The image writer also transforms linked fallback graphics.
                shape = (
                    editable_shape(self, e) or editable_outlined_rectangle(self, e)
                    if e.get("id") not in fallback_targets
                    else None
                )
                if shape is not None:
                    state["shapes"].append(shape)
                    bindings["shapes"].append(e.get("id"))
                    continue
                image = graphic_image(self, e)
                if image is not None:
                    state["images"].append(image)
                    bindings["images"].append(e.get("id"))
        from chemvas.features.cdxml_native_groups import editor_groups_from_native

        if any(group.get("id") for group in self.page.findall("group")):
            by_id: dict[str | None, ET.Element] = {
                key: element
                for key, element in native_objects_with_ids(self.root)
                if key
            }
            groups = editor_groups_from_native(
                self.page,
                parents=self.parents,
                node_ids={key: index for key, index in self.node_ids.items() if key},
                bindings=bindings,
                by_id=by_id,
            )
            if groups:
                state["groups"] = groups
        baseline = deepcopy(state)
        state["cdxml_source"] = dict(
            xml=ET.tostring(self.root, encoding="unicode"),
            offset=list(self.offset),
            atoms={str(i): e.get("id") for i, e in enumerate(self.nodes)},
            bonds={
                native_bond_key(b["a"], b["b"]): e.get("id")
                for b, e in zip(bonds, self.native_bonds, strict=True)
            },
            items=bindings,
            baseline_items=deepcopy(bindings),
            baseline=baseline,
        )
        build_document_payload(state, CANVAS_FILE_VERSION)
        return state

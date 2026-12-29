"""Update owned native CDXML by source identity without rebuilding untouched XML."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any, cast

from chemvas.domain.atom_aliases import (
    AMBIGUOUS_ELEMENT_LABELS,
    ATOM_ALIAS_DEFINITIONS,
)
from chemvas.domain.document.cdxml_source import native_bond_key, validate_cdxml_source
from chemvas.domain.document.cdxml_stereo_descriptors import (
    ATTACHMENT_ENDPOINTS,
    BOND_QUERIES,
    ENHANCED_STEREO,
    added_bond_sites,
    baseline_mark_charges,
    bond_edit_invalidates_hydrogens,
    bond_edit_keeps_stereo,
    discard_stale_attributes,
    has_elemental_coordination,
    live_attachments,
    requires_annotation_handling,
    stereo_edit_seeds,
)
from chemvas.domain.document.graph import AtomComponents
from chemvas.domain.document.inspection import validated_native_charge_plan
from chemvas.domain.elements import ATOMIC_NUMBERS
from chemvas.domain.isotopes import parse_isotope_label
from chemvas.features.cdxml_label_presentation import native_label_font
from chemvas.features.cdxml_native_palette import NativeColorPalette
from chemvas.features.cdxml_pages import (
    PAGE_SOURCE_ATTRIBUTE,
    apply_extracted_page_size,
)
from chemvas.features.cdxml_preservation import SPECIAL_BOND_STYLES
from chemvas.features.cdxml_reference_policy import (
    PRUNABLE_STEP_KEYS,
    REFERENCE_KEYS,
)
from chemvas.features.rendering import (
    incompatible_bond_style_reason,
    native_double_position,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

_REFERENCE_ATTRIBUTES = frozenset(REFERENCE_KEYS)
_GENERIC_NICKNAME = re.compile(r"R[0-9]*|X|A|Q")
NEUTRAL_HYDROGEN_LABELS = {"OH": ("O", 1), "NH2": ("N", 2)}


NATIVE_BOND_DISPLAYS = {
    "single": "Solid",
    "double": "Solid",
    "double_center": "Solid",
    "double_outer": "Solid",
    "double_left": "Solid",
    "triple": "Solid",
    "wedge": "WedgeBegin",
    "hash": "WedgedHashBegin",
    "hash_plain": "Hash",
    "wavy": "Wavy",
    "double_either": "Wavy",
    "dotted": "Dash",
    "dotted_double": "Dash",
    "dotted_double_center": "Dash",
    "dotted_double_outer": "Dash",
    "bold_in": "Bold",
    "bold_center": "Bold",
    "bold_out": "Bold",
}


class UnknownAttachmentError(ValueError):
    """A new bond has no known attachment on a contracted structure."""

    reason = "Cannot determine the attachment point for a new bond to a defined native contracted structure"

    def __init__(self) -> None:
        super().__init__(
            f"{self.reason}. Please undo the new bond before saving. The file was not replaced."
        )


def _graphics_by_superseding_id(
    root: ET.Element,
) -> dict[str | None, list[tuple[int, ET.Element]]]:
    """Index fallback graphics with their positions in the current tree."""
    fallbacks: dict[str | None, list[tuple[int, ET.Element]]] = {}
    for position, graphic in enumerate(root.iter("graphic")):
        fallbacks.setdefault(graphic.get("SupersededBy"), []).append(
            (position, graphic)
        )
    return fallbacks


def _arrow_fallbacks(
    identity: str,
    fallbacks: Mapping[str | None, list[tuple[int, ET.Element]]],
) -> Iterator[ET.Element]:
    """Visit each fallback once, in document order within each level."""
    pending: set[str | None] = {identity}
    visited: set[str | None] = set()
    while pending:
        wave = [entry for target in pending for entry in fallbacks.get(target, ())]
        visited.update(pending)
        pending.clear()
        for _, graphic in sorted(wave, key=lambda entry: entry[0]):
            target = graphic.get("id")
            if target not in visited:
                pending.add(target)
            yield graphic


def is_native_pure_element_label(symbol: str) -> bool:
    """True when ``symbol`` may be written as a native ``Element`` atomic number."""
    return (
        symbol in ATOMIC_NUMBERS
        and symbol not in ATOM_ALIAS_DEFINITIONS
        and symbol not in AMBIGUOUS_ELEMENT_LABELS
    )


def native_element_identity(symbol: str) -> tuple[int, int | None] | None:
    """Return the atomic number and any hydrogen count specified by the label."""
    if symbol in NEUTRAL_HYDROGEN_LABELS:
        element, count = NEUTRAL_HYDROGEN_LABELS[symbol]
        return ATOMIC_NUMBERS[element], count
    if is_native_pure_element_label(symbol):
        return ATOMIC_NUMBERS[symbol], None
    return None


def _matches_native_identity(node: ET.Element, label: str) -> bool:
    parsed = parse_isotope_label(label)
    symbol = parsed[0] if parsed else label
    if symbol not in ATOMIC_NUMBERS:
        return False
    mass = node.get("Isotope", "").lstrip("0")
    return (
        node.get("NodeType", "Element") == "Element"
        and "GenericNickname" not in node.attrib
        and node.find("fragment") is None
        and node.get("Element", "6") == str(ATOMIC_NUMBERS[symbol])
        and mass == (str(parsed[1]) if parsed else "")
    )


def native_label_conflicts(state: Mapping[str, object]) -> dict[int, str]:
    """Index conflicting imported captions once, keyed by stable model ID."""
    source = state.get("cdxml_source")
    if not isinstance(source, dict):
        return {}
    root = validate_cdxml_source(source, state)
    nodes = {node.get("id"): node for node in root.iter("n")}
    bindings = source["atoms"]
    conflicts: dict[int, str] = {}
    for key, atom in source["baseline"]["model"]["atoms"].items():
        native = bindings.get(str(key))
        label = atom["element"]
        if native is not None and not _matches_native_identity(nodes[native], label):
            conflicts[int(key)] = label
    return conflicts


def explicit_ambiguous_number(node: ET.Element, symbol: str) -> int | None:
    """Only a matching native element can disambiguate a drawn symbol."""
    if (
        symbol not in AMBIGUOUS_ELEMENT_LABELS
        or symbol in ATOM_ALIAS_DEFINITIONS
        or "Element" not in node.attrib
    ):
        return None
    number = ATOMIC_NUMBERS.get(symbol)
    text = node.find("t")
    if text is not None:
        runs = text.findall("s")
        label = "".join(
            (run.text or "" for run in runs) if runs else text.itertext()
        ).strip()
        if label and label != symbol:
            raise ValueError("Native atom conflicts with its element label.")
    if (
        number is None
        or node.get("Element") != str(number)
        or node.get("NodeType", "Element") != "Element"
        or "GenericNickname" in node.attrib
        or node.find("fragment") is not None
    ):
        raise ValueError("Native atom conflicts with its element label.")
    return number


def native_generic_nickname(symbol: str) -> str | None:
    """Return the native generic identity shared by writing and copy validation."""
    if not _GENERIC_NICKNAME.fullmatch(symbol):
        return None
    return "R" if symbol.startswith("R") else symbol


def native_hydrogen_count(value: str) -> int:
    """Decode a native NumHydrogens token without accepting signs or fractions."""
    if not value.isascii() or not value.isdecimal() or len(value) > 3:
        raise ValueError("Invalid native NumHydrogens.")
    return int(value)


def validate_native_label(
    node: ET.Element,
    identity: tuple[int, int | None],
    *,
    incompatible: bool,
    charged: bool = False,
) -> None:
    """Check written labels against the final bonds and retained native identity."""
    number, count = identity
    if (
        node.get("NodeType", "Element") != "Element"
        or "GenericNickname" in node.attrib
        or node.get("Element", "6") != str(number)
    ):
        kind = "hydrogen" if count is not None else "element"
        raise ValueError(f"Native atom conflicts with its {kind} label.")
    if count is None:
        return
    if incompatible:
        raise ValueError(
            "Native bonds conflict with the hydrogen label. "
            "Set the intended element and charge before adding bonds."
        )
    if charged or requires_annotation_handling(node):
        raise ValueError("Expected a neutral atom matching its hydrogen label.")
    stored = node.get("NumHydrogens")
    if stored is not None and native_hydrogen_count(stored) != count:
        raise ValueError("Native atom conflicts with its hydrogen label.")


class HydrogenLabelBonds[K: (int, str)]:
    """Neutral OH and NH2 each allow at most one external single bond."""

    def __init__(self, sites: Iterable[K]) -> None:
        self._total: dict[K, float | None] = dict.fromkeys(sites, 0.0)

    def add(self, a: K, b: K, order: float | None) -> None:
        for endpoint in (a, b):
            total = self._total.get(endpoint)
            if total is not None:
                # An unsupported order makes the site's valence indeterminate.
                self._total[endpoint] = None if order is None else total + order

    def incompatible_sites(self) -> set[K]:
        return {key for key, order in self._total.items() if order is None or order > 1}


def _require_exportable_bond(bond: dict[str, Any]) -> None:
    reason = incompatible_bond_style_reason(bond.get("style"), bond.get("order"))
    if reason is not None:
        raise ValueError(f"Cannot save bond: {reason}")


def _label_shown(atom: dict[str, Any]) -> bool:
    """True when an atom record draws its element symbol as native text."""
    return atom["element"] != "C" or bool(atom["explicit_label"])


def transform_native(
    e: ET.Element,
    *,
    sx: float = 1,
    sy: float = 1,
    tx: float = 0,
    ty: float = 0,
    independent_captions: frozenset[ET.Element] = frozenset(),
) -> None:
    for node in e.iter():
        if node in independent_captions:
            continue
        for key in (
            "p",
            "BoundingBox",
            "Head3D",
            "Tail3D",
            "Center3D",
            "MajorAxisEnd3D",
            "MinorAxisEnd3D",
            "CurvePoints",
        ):
            if key not in node.attrib:
                continue
            values = [float(v) for v in node.attrib[key].split()]
            if key.endswith("3D"):
                values[0] = values[0] * sx + tx
                values[1] = values[1] * sy + ty
            else:
                if len(values) % 2:
                    raise ValueError("Invalid native coordinate array.")
                values = [
                    v * (sx if i % 2 == 0 else sy) + (tx if i % 2 == 0 else ty)
                    for i, v in enumerate(values)
                ]
            if any(not math.isfinite(v) or abs(v) > 1000000 for v in values):
                raise ValueError("Native coordinate transform exceeds limits.")
            node.set(key, " ".join(f"{v:.12g}" for v in values))


def update_native_document(state: dict[str, Any], *, note_writer: Any = None) -> bytes:
    root, _ = native_document_tree(state, note_writer=note_writer)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + cast(
        "bytes", ET.tostring(root, encoding="utf-8")
    )


def native_document_tree(
    state: dict[str, Any], *, note_writer: Any = None
) -> tuple[ET.Element, dict[tuple[str, str | int], str]]:
    """Updated XML and the native IDs of its editable drawing records.

    The document-save boundary uses these bindings to retain scene paint order,
    including objects allocated during this write. The source state is untouched.
    """
    return _NativeWriter(state, note_writer).build()


class _NativeWriter:
    def __init__(self, state: dict[str, Any], note_writer: Any) -> None:
        self.state = state
        self.note_writer = None
        if note_writer is not None:
            # Note HTML omits whatever equals the document's text defaults, so
            # the caption writer must read it with the same defaults the editor
            # used, or omitted fonts become the toolkit's generic family.
            text_defaults = state.get("settings") or {}

            def write_note(
                root: ET.Element, node: ET.Element, note: dict[str, Any]
            ) -> None:
                note_writer(root, node, note, text_defaults)

            self.note_writer = write_note
        self.source = self.state["cdxml_source"]
        self.root = validate_cdxml_source(self.source, self.state)
        self.palette = NativeColorPalette(self.root)
        self.charge_plan = validated_native_charge_plan(self.state, self.root)
        page = self.root.find("page")
        assert page is not None
        self.page = page
        self.byid = {
            e.get("id"): e
            for e in self.root.iter()
            if e.tag not in {"font", "objecttag"}
        }
        self.parents = {
            child: parent for parent in self.root.iter() for child in parent
        }
        self.original = self.source["baseline"]
        self.offset = self.source["offset"]
        self.allocated = max(
            (int(k) for k in self.byid if k and k.isdigit()), default=0
        )
        self.old_atoms = {str(k): v for k, v in self.original["model"]["atoms"].items()}
        self.atoms = {str(k): v for k, v in self.state["model"]["atoms"].items()}
        self.atom_native = dict(self.source["atoms"])
        self.bond_native = dict(self.source["bonds"])
        self.label_hydrogens: dict[ET.Element, tuple[int, int]] = {}
        self.hydrogen_edits: set[str] = set()
        self.changed_nodes: set[str] = set()
        self.stale_stereo: set[ET.Element] = set()
        self.stale_circular: list[ET.Element] = []
        self.removed_ids: set[str] = set()
        self.unwrapped_groups: set[str] = set()
        self.edited_notes: set[str] = set()

    def fresh(self) -> str:
        self.allocated += 1
        return str(self.allocated)

    def delete(self, e: ET.Element) -> None:
        parent = self.parents.get(e)
        if parent is None:
            return
        try:
            parent.remove(e)
        except ValueError:
            # A prior edit may already have detached this child.
            return
        self._record_removed_ids(e)

    def _record_removed_ids(self, subtree: ET.Element) -> None:
        self.removed_ids.update(n.attrib["id"] for n in subtree.iter() if n.get("id"))

    def invalidate_stereo(self, e: ET.Element) -> None:
        """Drop CIP descriptors across the outermost fragment holding ``e``."""
        fragment = None
        node: ET.Element | None = e
        while node is not None:
            if node.tag == "fragment":
                fragment = node
            node = self.parents.get(node)
        if fragment is not None:
            self.stale_stereo.add(fragment)

    def update_atoms(self) -> None:
        changed = stereo_edit_seeds(self.original["model"], self.atoms)
        for key, native in self.source["atoms"].items():
            e = self.byid[native]
            before = self.old_atoms[key]
            after = self.atoms.get(key)
            if after is None:
                self.invalidate_stereo(e)
                self.delete(e)
                continue
            if after == before:
                continue
            if key in changed:
                self.invalidate_stereo(e)
            dx, dy = (after["x"] - before["x"], after["y"] - before["y"])
            if dx or dy:
                transform_native(e, tx=dx, ty=dy)
            if after["element"] != before["element"]:
                if requires_annotation_handling(e):
                    raise ValueError(
                        "Replacing a native charged or radical atom label requires explicit annotation handling; the file was not replaced."
                    )
                symbol = after["element"]
                clearing_ambiguous = (
                    symbol in AMBIGUOUS_ELEMENT_LABELS
                    and symbol not in ATOM_ALIAS_DEFINITIONS
                    and (prior := parse_isotope_label(before["element"])) is not None
                    and prior[0] == symbol
                    and _matches_native_identity(e, before["element"])
                )
                for child in list(e):
                    if child.tag in {"fragment", "t"}:
                        self._record_removed_ids(child)
                        e.remove(child)
                for prop in (
                    "Element",
                    "NodeType",
                    "GenericNickname",
                    "ElementList",
                    "Attachments",
                    "LinkCountLow",
                    "LinkCountHigh",
                    "NumHydrogens",
                    "Charge",
                    "Radical",
                    "Isotope",
                    *ENHANCED_STEREO,
                    "BondOrdering",
                    "Geometry",
                ):
                    e.attrib.pop(prop, None)
                if clearing_ambiguous:
                    e.set("Element", str(ATOMIC_NUMBERS[symbol]))
                    self.append_label(e, symbol)
                else:
                    self.write_atom_label(e, key, after)
                self.changed_nodes.add(native)
            elif after["explicit_label"] != before["explicit_label"]:
                symbol = after["element"]
                if symbol == "C":
                    self.set_carbon_label_visibility(e, after["explicit_label"])
                elif (
                    (isotope := parse_isotope_label(symbol))
                    and isotope[0] == "C"
                    and e.get("Isotope", "").lstrip("0") == str(isotope[1])
                ):
                    # A bare C caption needs an explicit Element for the importer
                    # to keep drawing the mass from Isotope on reopen.
                    if after["explicit_label"] and "Element" not in e.attrib:
                        e.set("Element", "6")
                    self.set_carbon_label_visibility(e, after["explicit_label"])
            if after["color"] != before["color"]:
                color = self.palette.index(after["color"])
                e.set("color", color)
                for run in e.findall("./t/s"):
                    run.set("color", color)

    def write_atom_label(
        self, node: ET.Element, key: str, atom: dict[str, Any]
    ) -> None:
        symbol = atom["element"]
        identity = native_element_identity(symbol)
        if identity is not None:
            number, count = identity
            node.set("Element", str(number))
            if count is not None:
                if self.charge_plan.charges.get(key):
                    raise ValueError(f"Native atom '{symbol}' must be neutral.")
                self.label_hydrogens[node] = (number, count)
        elif isotope := parse_isotope_label(symbol):
            if self.charge_plan.charges.get(key):
                raise ValueError(f"Native atom '{symbol}' must be neutral.")
            element, mass = isotope
            node.set("Element", str(ATOMIC_NUMBERS[element]))
            node.set("Isotope", str(mass))
        elif nickname := native_generic_nickname(symbol):
            node.set("NodeType", "GenericNickname")
            node.set("GenericNickname", nickname)
        else:
            raise ValueError(f"Native atom '{symbol}' requires an elemental label.")
        if _label_shown(atom):
            self.append_label(node, symbol)

    def invalidate_hydrogens(self, identity: str) -> None:
        """Implicit counts expire on a valence edit. Written labels need checking."""
        self.hydrogen_edits.add(identity)

    def check_edited_labels(self) -> None:
        """Leave untouched imports and contracted definitions in their native form."""
        if not self.hydrogen_edits:
            return
        for key, atom in self.atoms.items():
            label = NEUTRAL_HYDROGEN_LABELS.get(atom["element"])
            native = self.atom_native.get(key)
            if not label or native is None or native not in self.hydrogen_edits:
                continue
            node = self.byid[native]
            if (
                node.get("NodeType", "Element") != "Element"
                or node.find("fragment") is not None
            ):
                continue
            symbol, count = label
            # A native charged or radical site has a different valence
            # contract. Never reinterpret it as a neutral shorthand.
            if requires_annotation_handling(node):
                if key in self.charge_plan.edits:
                    raise ValueError(
                        f"Native atom '{atom['element']}' must be neutral."
                    )
                continue
            self.label_hydrogens[node] = (ATOMIC_NUMBERS[symbol], count)
        # Keep written counts until validation so edits cannot hide a conflict.
        for native in self.hydrogen_edits:
            node = self.byid[native]
            if node not in self.label_hydrogens:
                node.attrib.pop("NumHydrogens", None)

    def apply_label_hydrogens(
        self, *, clipboard_charges: set[str] | None = None
    ) -> None:
        """Keep displayed hydrogens consistent with the final chemical bonds."""
        if not self.label_hydrogens:
            return
        # After edits and clipboard restoration, XML holds the chemical order.
        # A fractional wedge or hash projects to a single bond in the model.
        bound_bonds = set(self.bond_native.values())
        hydrogen_bonds = HydrogenLabelBonds[str](
            node.attrib["id"] for node in self.label_hydrogens
        )
        for bond in self.root.iter("b"):
            if bond.get("id") not in bound_bonds:
                continue
            a, b = bond.attrib["B"], bond.attrib["E"]
            order = bond.get("Order", "1")
            hydrogen_bonds.add(
                a, b, None if order in SPECIAL_BOND_STYLES else float(order)
            )
        incompatible = hydrogen_bonds.incompatible_sites()
        for node, identity in self.label_hydrogens.items():
            native = node.attrib["id"]
            validate_native_label(
                node,
                identity,
                incompatible=native in incompatible,
                charged=clipboard_charges is not None and native in clipboard_charges,
            )
            node.set("NumHydrogens", str(identity[1]))

    def append_label(self, node: ET.Element, symbol: str) -> None:
        t = ET.SubElement(node, "t", p=node.get("p", ""))
        ET.SubElement(
            t,
            "s",
            font=native_label_font(self.root),
            size=self.root.get("LabelSize", "10"),
            face="96",
        ).text = symbol

    def set_carbon_label_visibility(self, e: ET.Element, visible: bool) -> None:
        if e.find("fragment") is not None or e.get("NodeType", "Element") != "Element":
            raise ValueError(
                "Showing or hiding a contracted native label is unsupported; the file was not replaced."
            )
        labels = e.findall("t")
        if visible:
            if not labels:
                self.append_label(e, "C")
                if e.get("color"):
                    for run in e.findall("./t/s"):
                        run.set("color", e.attrib["color"])
            return
        for label in labels:
            self._record_removed_ids(label)
            e.remove(label)

    def _new_atom_fragments(self) -> Iterator[tuple[str, ET.Element]]:
        """Yield new atoms and their destination fragments in model order.

        New atoms bonded to each other form one component, whatever order the
        model stores them in (Undo re-inserts a deleted atom at the end). A
        component bonded to an existing native fragment joins it; any other
        component gets one fresh fragment. A component
        bridging two existing fragments is left to the bond check, which
        refuses that merge.
        """
        components = AtomComponents(
            key for key in self.atoms if key not in self.atom_native
        )
        new = components.atom_ids
        if not new:
            return

        anchors: dict[str, set[str]] = {}
        for bond in self.state["model"]["bonds"]:
            a, b = str(bond["a"]), str(bond["b"])
            if a in new and b in new:
                components.join(a, b)
            elif a in new and b in self.atom_native:
                anchors.setdefault(a, set()).add(self.atom_native[b])
            elif b in new and a in self.atom_native:
                anchors.setdefault(b, set()).add(self.atom_native[a])

        component_natives: dict[str, set[str]] = {}
        for key, natives in anchors.items():
            component_natives.setdefault(components.root(key), set()).update(natives)
        component_fragment = {
            component: self.parents[self.byid[min(natives, key=int)]]
            for component, natives in component_natives.items()
        }
        # Allocate a fresh fragment just before its first atom so that fragment
        # and atom IDs remain interleaved in the original model order.
        for key in new:
            component = components.root(key)
            fragment = component_fragment.get(component)
            if fragment is None:
                fragment = ET.SubElement(self.page, "fragment", id=self.fresh())
                component_fragment[component] = fragment
            yield key, fragment

    def add_atoms(self, *, atomic_numbers: dict[str, int] | None = None) -> None:
        for key, fragment in self._new_atom_fragments():
            after = self.atoms[key]
            node = ET.SubElement(
                fragment,
                "n",
                id=self.fresh(),
                p=f"{after['x'] + self.offset[0]:.12g} {after['y'] + self.offset[1]:.12g}",
                color=self.palette.index(after["color"]),
            )
            if atomic_numbers and key in atomic_numbers:
                node.set("Element", str(atomic_numbers[key]))
                symbol = after["element"]
                if explicit_ambiguous_number(node, symbol) is None:
                    raise ValueError("Native atom conflicts with its element label.")
                self.append_label(node, symbol)
            else:
                self.write_atom_label(node, key, after)
            self.atom_native[key] = node.attrib["id"]
            self.byid[node.attrib["id"]] = node
            self.parents[node] = fragment

    def update_charges(self) -> None:
        pasted = baseline_mark_charges(self.source)
        for key in pasted.keys() | self.charge_plan.edits.keys():
            if key not in self.atoms:
                continue
            native = self.atom_native[key]
            # Materializing a baseline paste mark writes Charge without an edit.
            if pasted.get(key) != self.charge_plan.edits.get(key):
                self.changed_nodes.add(native)
                self.invalidate_stereo(self.byid[native])
                self.invalidate_hydrogens(native)
            if key not in self.charge_plan.edits:
                # A pasted mark was removed. Its XML was already neutral.
                continue
            charge = self.charge_plan.edits[key]
            if charge:
                self.byid[native].set("Charge", str(charge))
            else:
                self.byid[native].attrib.pop("Charge", None)

    def check_query_caption(self, bond: ET.Element) -> None:
        # ChemDraw stores the query caption as editable text. Keeping
        # "Any" on a newly explicit double bond would contradict its order.
        if bond.get("Order") not in SPECIAL_BOND_STYLES:
            return
        for caption in bond.findall("objecttag[@Name='query']/t"):
            if caption.get("id") in self.source["items"].get("notes", ()):
                text = "".join(caption.itertext()).strip()
                raise ValueError(
                    f"Remove the query label {text!r} on bond #{bond.get('id')} "
                    "or undo the bond change before saving. The file was not replaced."
                )

    def _add_bond(self, fragment: ET.Element) -> ET.Element:
        bond = ET.SubElement(fragment, "b", id=self.fresh())
        self.byid[bond.attrib["id"]] = bond
        self.parents[bond] = fragment
        return bond

    def update_bonds(self) -> None:
        old_bonds = {
            native_bond_key(b["a"], b["b"]): b for b in self.original["model"]["bonds"]
        }
        bonds = {
            native_bond_key(b["a"], b["b"]): b for b in self.state["model"]["bonds"]
        }
        added = added_bond_sites(old_bonds, bonds)
        retyped = {
            native
            for key, native in self.source["atoms"].items()
            if key in self.atoms
            and self.old_atoms[key]["element"] != self.atoms[key]["element"]
        }
        for key, native in self.source["bonds"].items():
            if key not in bonds:
                self._remove_bond(native)
        for key, bond in bonds.items():
            native = self.source["bonds"].get(key)
            if native:
                e = self.byid[native]
                if "BondCircularOrdering" in e.attrib and added.intersection(
                    (bond["a"], bond["b"])
                ):
                    self.stale_circular.append(e)
                attachments = live_attachments(e, retyped)
                for endpoint, name in ATTACHMENT_ENDPOINTS:
                    if e.attrib[endpoint] not in attachments:
                        e.attrib.pop(name, None)
            if native and bond == old_bonds[key]:
                continue
            before = old_bonds.get(key)
            if native and before and bond_edit_keeps_stereo(before, bond):
                e = self.byid[native]
                if bond["color"] != before["color"]:
                    e.set("color", self.palette.index(bond["color"]))
                if bond["style"] != before["style"]:
                    e.set(
                        "DoublePosition",
                        native_double_position(bond["style"], bond["order"]),
                    )
                continue
            self._write_structural_bond(
                key, bond, before, native, attachments if native else {}
            )

    def _remove_bond(self, native: str) -> None:
        e = self.byid[native]
        self.invalidate_stereo(e)
        self.removed_ids.add(native)
        self.delete(e)
        # Only ordinary elemental coordination can be discarded here.
        # Fragment/NamedAlternativeGroup ordering maps attachment points
        # and must still pass reference validation before any cleanup.
        for identity in (e.attrib["B"], e.attrib["E"]):
            node = self.byid[identity]
            self.invalidate_hydrogens(identity)
            if identity not in self.removed_ids and has_elemental_coordination(node):
                node.attrib.pop("BondOrdering", None)
                node.attrib.pop("Geometry", None)

    def _write_structural_bond(
        self,
        key: str,
        bond: dict[str, Any],
        before: dict[str, Any] | None,
        native: str | None,
        attachments: dict[str, str],
    ) -> None:
        """Write a new or chemically changed bond after checking its attachment sites."""
        _require_exportable_bond(bond)
        begin, end = (
            self.atom_native[str(bond["a"])],
            self.atom_native[str(bond["b"])],
        )
        if not native:
            for identity in (begin, end):
                if self.byid[identity].find("fragment") is not None:
                    # Accepted legacy XML may omit or misstate NodeType;
                    # the retained direct fragment is the definition.
                    # The editor has no port selection or unused-port state.
                    # SDK BondOrdering/ConnectionOrder map chemical ports;
                    # BeginAttach/EndAttach only locate label characters.
                    # Missing ordering (including one-port definitions) is
                    # not permission to assign a new bond. update_atoms has
                    # already removed definitions for genuine label retypes.
                    raise UnknownAttachmentError
        if self.parents[self.byid[begin]] is not self.parents[self.byid[end]]:
            raise ValueError(
                "Connecting two native fragments is not yet supported; saving was cancelled without replacing the file."
            )
        self.invalidate_stereo(self.byid[begin])
        e = (
            self.byid[native]
            if native
            else self._add_bond(self.parents[self.byid[begin]])
        )
        self.check_query_caption(e)
        if bond_edit_invalidates_hydrogens(before, bond, e.get("Order")):
            for identity in (begin, end):
                self.invalidate_hydrogens(identity)
        self.bond_native[key] = e.attrib["id"]
        # SDK BeginAttach/EndAttach are label-character offsets, not port
        # numbers. Bind them to the original XML endpoints: importing an
        # End-style wedge/hash may already have reversed the model's a/b.
        for prop in (
            "BondCircularOrdering",
            "Display2",
            *BOND_QUERIES,
            "BeginAttach",
            "EndAttach",
        ):
            e.attrib.pop(prop, None)
        e.set("B", begin)
        e.set("E", end)
        e.set("Order", str(bond["order"]))
        e.set("Display", NATIVE_BOND_DISPLAYS[bond["style"]])
        e.set("color", self.palette.index(bond["color"]))
        if native:
            for endpoint, name in ATTACHMENT_ENDPOINTS:
                if e.attrib[endpoint] in attachments:
                    e.set(name, attachments[e.attrib[endpoint]])
        if bond["order"] == 2:
            e.set(
                "DoublePosition",
                native_double_position(bond["style"], bond["order"]),
            )
        else:
            e.attrib.pop("DoublePosition", None)
        for identity in (begin, end):
            node = self.byid[identity]
            if native and not has_elemental_coordination(node):
                # Existing bond IDs still identify the same attachment
                # points, even when the drawing direction is reversed.
                node.attrib.pop("Geometry", None)
            else:
                self.changed_nodes.add(identity)

    def update_items(self) -> None:
        # A bracket's repeat count can be nested in the graphic XML and
        # independently editable as a note. Only the note owns its position.
        captions = frozenset(
            self.byid[identity]
            for identity in self.source["baseline_items"].get("notes", [])
            if identity is not None
        )
        for collection, original_bindings in self.source["baseline_items"].items():
            # Coordinate and style edits preserve fallback membership. Rebuild
            # after a deletion or conversion from a legacy graphic to an arrow.
            fallbacks = None
            active_bindings = self.source["items"].get(
                collection, [None] * len(self.state.get(collection, []))
            )
            current = {
                identity: item
                for identity, item in zip(
                    active_bindings, self.state.get(collection, []), strict=True
                )
                if identity is not None
            }
            for identity, before in zip(
                original_bindings, self.original.get(collection, []), strict=True
            ):
                if identity is None:
                    continue
                e = self.byid[identity]
                after = current.get(identity)
                if after is None:
                    if (
                        e.find("represent") is not None
                        and identity not in self.charge_plan.deleted_graphics
                    ):
                        raise ValueError(
                            "Deleting a native chemical annotation requires updating its atom property; the file was not replaced."
                        )
                    self.removed_ids.add(identity)
                    self.delete(e)
                    fallbacks = None
                    continue
                if after == before:
                    continue
                if collection == "images":
                    if after["data_base64"] != before["data_base64"] or after.get(
                        "opacity", 1
                    ) != before.get("opacity", 1):
                        raise ValueError(
                            "Native CDXML graphics retain their vector artwork; replacing their raster projection or opacity is unsupported."
                        )
                    sx, sy = (
                        after["width"] / before["width"],
                        after["height"] / before["height"],
                    )
                    tx = (
                        after["x"]
                        + self.offset[0]
                        - sx * (before["x"] + self.offset[0])
                    )
                    ty = (
                        after["y"]
                        + self.offset[1]
                        - sy * (before["y"] + self.offset[1])
                    )
                    transform_native(
                        e, sx=sx, sy=sy, tx=tx, ty=ty, independent_captions=captions
                    )
                    if fallbacks is None:
                        fallbacks = _graphics_by_superseding_id(self.root)
                    for _, graphic in fallbacks.get(identity, []):
                        transform_native(
                            graphic,
                            sx=sx,
                            sy=sy,
                            tx=tx,
                            ty=ty,
                            independent_captions=captions,
                        )
                elif collection == "shapes":
                    from chemvas.features.cdxml_editable_shapes import (
                        update_outlined_rectangle,
                        update_shape,
                    )

                    if before["stroke_style"] == "none":
                        update_shape(e, before, after, self.offset, self.palette.index)
                    else:
                        update_outlined_rectangle(e, before, after, self.offset)
                elif collection == "arrows":
                    from chemvas.features.cdxml_editable_arrows import update_arrow

                    original_tag = e.tag
                    update_arrow(e, before, after, self.offset, self.palette.index)
                    # Update transitive legacy line copies as well. Their IDs may
                    # themselves be used by reaction metadata.
                    if fallbacks is None or original_tag != e.tag:
                        fallbacks = _graphics_by_superseding_id(self.root)
                    for graphic in _arrow_fallbacks(identity, fallbacks):
                        if graphic.find(".//represent") is not None:
                            raise ValueError(
                                "Editing a native chemical annotation requires updating its atom property."
                            )
                        if graphic.get("GraphicType", "Line") != "Line":
                            raise ValueError("Native arrow fallback is not a line.")
                        coordinates = [
                            after[key][axis] + self.offset[axis]
                            for key in ("end", "start")
                            for axis in (0, 1)
                        ]
                        graphic.set(
                            "BoundingBox",
                            " ".join(f"{v:.12g}" for v in coordinates),
                        )
                        if after.get("color") != before.get("color"):
                            graphic.set(
                                "color",
                                self.palette.index(after.get("color") or "#000000"),
                            )
                elif collection == "notes":
                    transform_native(
                        e, tx=after["x"] - before["x"], ty=after["y"] - before["y"]
                    )
                    if after.get("rotation", 0) != before.get("rotation", 0):
                        raise ValueError(
                            "Rotation of native captions is not yet supported."
                        )
                    if after["text"] != before["text"] or after.get(
                        "html"
                    ) != before.get("html"):
                        if self.note_writer is None:
                            raise ValueError(
                                "Native rich-text writer is required for caption edits."
                            )
                        self.note_writer(self.root, e, after)
                        self.edited_notes.add(identity)

    def remove_deleted_fallbacks(self) -> None:
        # Superseded graphics are hidden alternate representations of their target,
        # not independent artwork. Remove the fallback too, never reactivate it.
        pending = [identity for identity in self.removed_ids if identity]
        if not pending:
            return
        fallbacks = _graphics_by_superseding_id(self.root)
        while pending:
            for _, graphic in fallbacks.pop(pending.pop(), []):
                if graphic.find(".//represent") is not None:
                    raise ValueError(
                        "Deleting a native chemical annotation requires updating its atom property; the file was not replaced."
                    )
                pending.extend(
                    n.attrib["id"]
                    for n in graphic.iter()
                    if n.get("id") and n.attrib["id"] not in self.removed_ids
                )
                self.delete(graphic)

    def detach_chemical_properties(self) -> None:
        # A ChemDraw chemical property links a caption (formula, weight, ...)
        # to the objects it was computed from. Chemvas treats the caption as
        # plain text. Once the caption is edited or deleted, or the structure
        # loses an object, the link no longer describes that text: drop the
        # link and keep whatever caption remains as ordinary text.
        if not self.edited_notes and not self.removed_ids:
            return
        for e in list(self.root.iter("chemicalproperty")):
            display = e.get("ChemicalPropertyDisplayID", "")
            references = {display, *e.get("BasisObjects", "").split()}
            if display in self.edited_notes or self.removed_ids & references:
                self.delete(e)

    def validate_references(self) -> None:
        if not self.removed_ids:
            return
        # An unwrapped group's members still exist, so a step naming the group
        # is not pruned like one naming a deleted object; it refuses the save.
        deleted = self.removed_ids - self.unwrapped_groups
        for e in self.root.iter():
            # Most nodes have no reference attributes. Keep the policy order
            # below for nodes with multiple broken references.
            if _REFERENCE_ATTRIBUTES.isdisjoint(e.attrib):
                continue
            if e.tag == "step":
                for key in PRUNABLE_STEP_KEYS:
                    references = e.get(key, "").split()
                    if not deleted.isdisjoint(references):
                        remaining = [r for r in references if r not in deleted]
                        if remaining:
                            e.set(key, " ".join(remaining))
                        else:
                            e.attrib.pop(key)
            for key in REFERENCE_KEYS:
                value = e.get(key)
                if not value:
                    continue
                broken = self.removed_ids.intersection(value.split())
                if broken and broken <= self.unwrapped_groups:
                    raise ValueError(
                        f"Ungrouping this native group would break native {e.tag}.{key} references; group its members again before saving."
                    )
                if broken:
                    raise ValueError(
                        f"Deleting this object would break native {e.tag}.{key} references; undo the deletion before saving."
                    )

    def build(self) -> tuple[ET.Element, dict[tuple[str, str | int], str]]:
        if PAGE_SOURCE_ATTRIBUTE in self.root.attrib:
            apply_extracted_page_size(self.page, self.state)
        self.update_atoms()
        self.add_atoms()
        self.update_charges()
        self.update_bonds()
        self.update_items()
        self.remove_deleted_fallbacks()
        self.parents = {
            child: parent for parent in self.root.iter() for child in parent
        }
        from chemvas.features.cdxml_native_groups import sync_native_groups_on_save

        # Unwrapped group IDs are gone from the XML like deleted objects: their
        # chemical property links detach and other references refuse the save.
        self.unwrapped_groups = sync_native_groups_on_save(
            self.page,
            parents=self.parents,
            by_id=self.byid,
            state=self.state,
            source=self.source,
        )
        self.removed_ids |= self.unwrapped_groups
        self.detach_chemical_properties()
        self.validate_references()
        # Check deleted references first, including simultaneous delete + sprout.
        for bond in self.stale_circular:
            bond.attrib.pop("BondCircularOrdering", None)
        for fragment in self.stale_stereo:
            discard_stale_attributes(fragment)
        self.check_edited_labels()
        self.apply_label_hydrogens()
        # Other bond, label or charge edits still invalidate node coordination.
        for identity in self.changed_nodes:
            e = self.byid[identity]
            for key in ("BondOrdering", "Geometry"):
                e.attrib.pop(key, None)
        from chemvas.features.cdxml_new_objects import append_new_objects

        items = append_new_objects(
            self.root,
            self.state,
            fresh=self.fresh,
            color_index=self.palette.index,
            note_writer=self.note_writer,
            atom_native=self.atom_native,
        )
        objects: dict[tuple[str, str | int], str] = {
            ("atoms", key): identity for key, identity in self.atom_native.items()
        }
        objects.update(
            (("bonds", key), identity) for key, identity in self.bond_native.items()
        )
        objects.update(
            ((kind, index), identity)
            for kind, identities in items.items()
            for index, identity in enumerate(identities)
            if identity is not None
        )
        return self.root, objects

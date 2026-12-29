"""Consistent native charge edits for inspection and saving.

Native Charge attributes own the electronic value of imported atoms; their
Symbol graphics are image projections. Only two edits are understood: deleting
one supported +/- glyph that alone represents its atom's Charge, and adding one
new Chemvas charge mark to a plain atom. Untouched native records are not
checked here and stay exactly as they are. Inspection (``for_write=False``)
only derives effective native charges; constraints that exist because the
native writer cannot serialize a form are applied when ``for_write`` is set.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from itertools import repeat
from typing import TYPE_CHECKING, Any

from .cdxml_labels import native_generic_nickname
from .cdxml_source import native_objects_with_ids
from .cdxml_stereo_descriptors import has_native_radical
from .marks import CHARGE_MARK_POLARITY

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

# Native SymbolType names for charge marks; formal-charge deltas live in
# CHARGE_MARK_POLARITY.
MARK_SYMBOLS = {
    "plus": "Plus",
    "circled_plus": "CirclePlus",
    "minus": "Minus",
    "circled_minus": "CircleMinus",
}
SYMBOL_CHARGES = {
    symbol: CHARGE_MARK_POLARITY[kind] for kind, symbol in MARK_SYMBOLS.items()
}


@dataclass(frozen=True)
class ChargeEditPlan:
    # Model atom key -> effective native Charge, as the attribute would read.
    charges: dict[str, int]
    # Model atom key -> new Charge for real changes only; 0 removes the attribute.
    edits: dict[str, int]
    # Removed native glyphs whose Charge the edits above account for.
    deleted_graphics: frozenset[str]


@dataclass(frozen=True)
class _ChargeSource:
    root: ET.Element
    by_id: Mapping[str, ET.Element]

    @cached_property
    def representation_counts(self) -> dict[str, int]:
        """Only charge edits that can conflict with artwork need this scan."""
        counts: dict[str, int] = {}
        for reference in self.root.iter("represent"):
            target = reference.get("object")
            if target is not None:
                counts[target] = counts.get(target, 0) + 1
        return counts


def charge_edit_plan(
    state: Mapping[str, Any],
    root: ET.Element,
    *,
    for_write: bool = True,
    by_id: Mapping[str, ET.Element] | None = None,
) -> ChargeEditPlan:
    """Resolve charge edits against the unmodified source XML in ``root``."""
    source = state["cdxml_source"]
    if by_id is None:
        by_id = dict(native_objects_with_ids(root))
    native_atoms: Mapping[str, str] = source["atoms"]
    xml = _ChargeSource(root, by_id)
    charges = {
        str(key): int(by_id[native].attrib["Charge"])
        for key, native in native_atoms.items()
        if "Charge" in by_id[native].attrib
    }

    deleted = _deleted_charge_graphics(state, xml)
    marks = state.get("marks", [])
    atoms = (
        {str(k): v for k, v in state["model"]["atoms"].items()}
        if marks or deleted
        else {}
    )
    marked: dict[str, int] = {}
    repeated: set[str] = set()
    for identity, mark in zip(
        source.get("items", {}).get("marks", repeat(None, len(marks))),
        marks,
        strict=True,
    ):
        if identity is not None or not isinstance(mark, Mapping):
            continue
        kind = mark.get("kind")
        if not isinstance(kind, str) or kind not in MARK_SYMBOLS:
            continue
        if mark.get("atom_id") is None:
            continue
        key = str(mark["atom_id"])
        if key not in atoms:
            raise ValueError("Invalid Chemvas document state: mark atom is invalid.")
        # Even cancelling marks are multiple edits. Report them in atom order below.
        if for_write and key in marked:
            repeated.add(key)
        marked[key] = marked.get(key, 0) + CHARGE_MARK_POLARITY[kind]

    if not marked and not deleted:
        return ChargeEditPlan(charges, {}, frozenset())

    annotations = {
        str(k): v for k, v in (state["model"].get("atom_annotations") or {}).items()
    }
    cleared = set(deleted.values())
    edits: dict[str, int] = {}
    for key in sorted(cleared | set(marked)):
        if key not in atoms:
            continue  # The native atom was deleted together with its glyph.
        charge = marked.get(key, 0)
        native = native_atoms.get(key)
        node = by_id[native] if native is not None else None
        before = int(node.get("Charge", "0")) if node is not None else 0
        retained = node is not None and key not in cleared
        if not for_write:
            if retained and before:
                # The resolver compares the undeleted native Charge with marks.
                continue
        elif key in repeated:
            raise ValueError(
                f"Chemvas atom {key} has several new charge marks; a native save supports one per atom."
            )
        elif charge and native_generic_nickname(atoms[key]["element"]):
            # Checked on the current label: a native atom may have been renamed.
            raise ValueError(
                "Charge marks on generic atoms are unsupported; the file was not replaced."
            )
        elif (
            node is not None
            and retained
            and (
                before
                or has_native_radical(node)
                or native in xml.representation_counts
                or not _plain_atom(node)
            )
        ):
            raise ValueError(
                f"Chemvas atom {key} keeps native charge, radical or label data; delete its native charge glyph before adding a charge mark."
            )
        else:
            annotation = annotations.get(key) or {}
            if (
                annotation.get("radical_electrons")
                or annotation.get("formal_charge", charge) != charge
            ):
                raise ValueError(
                    f"Conflicting charge annotation and marks for Chemvas atom {key}; the file was not replaced."
                )
        if charge != before:
            edits[key] = charge
        if charge:
            charges[key] = charge
        else:
            charges.pop(key, None)
    return ChargeEditPlan(charges, edits, frozenset(deleted))


def sole_charge_reference(graphic: ET.Element) -> ET.Element | None:
    """Return a single direct Charge reference only if no other XML would be lost."""
    if len(graphic) != 1:
        return None
    ref = graphic[0]
    if ref.tag != "represent" or ref.get("attribute") != "Charge" or len(ref):
        return None
    return ref


def _deleted_charge_graphics(
    state: Mapping[str, Any],
    xml: _ChargeSource,
) -> dict[str, str]:
    """Resolve removed native symbols to their model atoms before applying marks."""
    source = state["cdxml_source"]
    images = state.get("images", [])
    bindings = source.get("items", {}).get("images", repeat(None, len(images)))
    current = {
        identity
        for identity, _ in zip(bindings, images, strict=True)
        if identity is not None
    }
    deleted: dict[str, str] = {}
    atom_keys: dict[str, str] | None = None
    for identity in source.get("baseline_items", {}).get("images", []):
        if identity is None or identity in current:
            continue
        graphic = xml.by_id[identity]
        represent = sole_charge_reference(graphic)
        if represent is None and graphic.find(".//represent") is None:
            continue
        target = represent.get("object", "") if represent is not None else ""
        if atom_keys is None:
            atom_keys = {native: str(key) for key, native in source["atoms"].items()}
        key = atom_keys.get(target)
        node = xml.by_id.get(target)
        if (
            represent is None
            or graphic.tag != "graphic"
            or graphic.get("GraphicType") != "Symbol"
            or graphic.get("SymbolType") not in SYMBOL_CHARGES
            or key is None
            or node is None
            or xml.representation_counts[target] != 1
            or not _plain_atom(node)
            or has_native_radical(node)
            or int(node.get("Charge", "0"))
            != SYMBOL_CHARGES[graphic.attrib["SymbolType"]]
        ):
            raise ValueError(
                "Deleting a native chemical annotation requires updating its atom property; the file was not replaced."
            )
        deleted[identity] = key
    return deleted


def _plain_atom(node: ET.Element) -> bool:
    return (
        node.tag == "n"
        and node.get("NodeType", "Element") == "Element"
        and node.find(".//n") is None
    )

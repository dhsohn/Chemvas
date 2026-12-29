"""Render-only preparation of external CDXML and native annotation projections."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from chemvas.domain.document.cdxml_source import parse_native_xml
from chemvas.domain.document.cdxml_stereo_descriptors import has_native_radical
from chemvas.domain.document.inspection import document_annotations, document_model
from chemvas.domain.document.marks import CHARGE_MARK_POLARITY
from chemvas.features.cdxml_native_transfer_policy import CIRCLED_SIGN, TRAILING_SIGN
from chemvas.features.cdxml_standard_depiction import (
    depict_standard_cdxml,
    hydroxyl_label,
)
from chemvas.features.document_composition import MAX_ELECTRONIC_MARKS_PER_ATOM
from chemvas.features.insertion import AnnotationMarkPlacement

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

_SIGNS = TRAILING_SIGN | CIRCLED_SIGN
_DOTS = frozenset("·•⋅∙.")


def _terminal_ink(label: str) -> tuple[set[int], int]:
    """Look at both label ends. Internal hyphens and decimal points are text."""
    signs: set[int] = set()
    dots = 0
    for direction in (iter(label), reversed(label)):
        for char in direction:
            if char in _SIGNS:
                signs.add(_SIGNS[char])
            elif char in _DOTS:
                dots += 1
            elif not char.isspace():
                break
        else:
            # A label made entirely of ink has no separate trailing run.
            break
    return signs, dots


def native_annotation_render_state(state: dict[str, Any]) -> dict[str, Any]:
    """Return state unchanged, or a detached rendering copy with missing ink.

    Never attach the generated marks to an editable document. Native attributes
    continue to own the electronic values, independently of their depiction.
    """
    source = state.get("cdxml_source")
    if not source:
        return state
    root = parse_native_xml(source["xml"])
    nodes = {node.get("id"): node for node in root.iter("n")}
    represented = {
        (ref.get("object"), ref.get("attribute")) for ref in root.iter("represent")
    }
    model = document_model(state)
    inspection_marks = []
    for mark in state["marks"]:
        native = source["atoms"].get(str(mark.get("atom_id")))
        if native is None:
            inspection_marks.append(mark)
            continue
        if mark["kind"] in CHARGE_MARK_POLARITY:
            represented.add((native, "Charge"))
        elif mark["kind"] == "radical":
            represented.add((native, "Radical"))
            # On re-projection the generated dot alone is not the native
            # electron count. Keep it represented, but out of inspection.
            atom = model.atoms.get(mark["atom_id"])
            if (
                mark.get("_auto_position")
                and nodes[native].get("Radical") in ("Triplet", "3")
                and atom is not None
                and _terminal_ink(atom.element)[1] == 1
            ):
                continue
        inspection_marks.append(mark)

    annotations = document_annotations(
        {**state, "marks": inspection_marks}, model, native_root=root
    )
    placement = AnnotationMarkPlacement(model)
    extra = []
    labels = {}
    stored = state["model"]["atoms"]
    baseline = source["baseline"]["model"]["atoms"]
    for key, native in source["atoms"].items():
        atom_id = int(key)
        atom = model.atoms.get(atom_id)
        if atom is None:
            continue
        node = nodes[native]
        annotation = annotations.get(atom_id, {})
        native_radical = has_native_radical(node)
        # A saved native snapshot bypasses graph preprocessing. Respect only
        # explicit hydrogen counts or the author's literal OH, and never revive
        # isotope data discarded by an atom retype.
        if (
            node.get("Element") == "8"
            and node.get("NodeType", "Element") == "Element"
            and node.find("fragment") is None
            and not annotation.get("formal_charge")
            and not native_radical
            and (node.get("NumHydrogens") == "1" or atom.element == "OH")
            and baseline[atom_id if atom_id in baseline else key]["element"]
            == atom.element
        ):
            label = hydroxyl_label(node)
            if label and atom.element in ("OH", label[:-1]) and atom.element != label:
                stored_key = atom_id if atom_id in stored else key
                labels[stored_key] = {
                    **stored[stored_key],
                    "element": label,
                    "explicit_label": True,
                }
        charge = annotation.get("formal_charge", 0)
        electrons = annotation.get("radical_electrons", 0)
        if not (charge or electrons or native_radical):
            continue
        # Inline charge and electron runs are already part of the visible
        # label. Check both independently for radical ions.
        missing = {}
        signs, dots = _terminal_ink(atom.element)
        if charge and any(sign * charge < 0 for sign in signs):
            raise ValueError(
                f"Inline sign conflicts with native charge on atom {native}."
            )
        if (native, "Charge") not in represented and not signs:
            missing["formal_charge"] = charge
        if (native, "Radical") not in represented:
            if not dots and native_radical and "radical_electrons" not in annotation:
                raise ValueError(
                    f"Cannot depict native radical {node.get('Radical')!r} on atom {native}."
                )
            missing["radical_electrons"] = max(0, electrons - dots)
        if sum(map(abs, missing.values())) > MAX_ELECTRONIC_MARKS_PER_ATOM:
            raise ValueError(f"Too many native electronic marks on atom {native}.")
        for kind, (dx, dy) in placement.marks_for_atom(atom_id, missing):
            extra.append(
                {
                    "atom_id": atom_id,
                    "kind": kind,
                    "color": atom.color,
                    "x": atom.x + dx,
                    "y": atom.y + dy,
                    "_auto_position": True,
                }
            )
    if not labels and not extra:
        return state
    result = {**state, "marks": [*state["marks"], *extra]}
    if labels:
        result["model"] = {**state["model"], "atoms": {**stored, **labels}}
    return result


def maybe_preprocess_external_cdxml(text: str, root: ET.Element) -> str:
    page = root.find("page")
    if page is None or len(page) != 1 or page[0].tag != "fragment":
        return text
    fragment = page[0]
    positioned = None
    unlabeled_oxygen = False
    for node in fragment:
        if node.tag == "b":
            continue
        if node.tag != "n" or node.find("fragment") is not None:
            return text
        has_position = node.get("p") is not None
        if positioned is not None and positioned != has_position:
            return text
        positioned = has_position
        if has_position and node.get("Element") == "8" and node.find("t") is None:
            unlabeled_oxygen = True
    # A complete drawing only needs depiction for an implicit hydroxyl.
    if positioned is None or (positioned and not unlabeled_oxygen):
        return text
    depicted, _ = depict_standard_cdxml(text)
    return depicted

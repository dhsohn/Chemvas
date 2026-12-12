"""Keep explicitly linked native charge images aligned with patched atoms."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from chemvas.domain.document.cdxml_source import (
    native_ids_for_collection,
    parse_native_xml,
)

if TYPE_CHECKING:
    from chemvas.domain.document import MoleculeModel


def translate_linked_charge_images(state: dict[str, Any], model: MoleculeModel) -> None:
    """Apply each atom's net displacement once, before replacing the old model."""
    source = state.get("cdxml_source")
    images = state.get("images", [])
    if not source or not images:
        return

    deltas = {}
    for key, old in state["model"]["atoms"].items():
        atom = model.atoms.get(int(key))
        identity = source["atoms"].get(str(key))
        if atom is None or identity is None:
            continue
        dx, dy = atom.x - old["x"], atom.y - old["y"]
        if dx or dy:
            deltas[identity] = (dx, dy)
    if not deltas:
        return

    # Only move independently bound images. The native writer transforms
    # nested node artwork and superseded graphics with their owners.
    bindings = native_ids_for_collection(source["items"], "images", len(images))
    by_id = {
        key: image
        for key, image in zip(bindings, images, strict=True)
        if key is not None
    }
    for graphic in parse_native_xml(source["xml"]).iter("graphic"):
        image = by_id.get(graphic.get("id", ""))
        if image is None:
            continue
        links = {
            (ref.get("attribute"), ref.get("object", ""))
            for ref in graphic.findall("represent")
        }
        for attribute, target in links:
            if attribute != "Charge" or target not in deltas:
                continue
            if len(links) != 1:
                raise ValueError("ambiguous native Charge graphic for this atom")
            dx, dy = deltas[target]
            image["x"] += dx
            image["y"] += dy

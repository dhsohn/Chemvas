"""Count model and scene records before expanding a document for rendering."""

from collections.abc import Mapping


def graphics_record_count(state: Mapping[str, object]) -> int:
    model = state.get("model")
    if not isinstance(model, Mapping):
        raise ValueError("Invalid Chemvas file.")
    atoms = model.get("atoms")
    bonds = model.get("bonds")
    if not isinstance(atoms, Mapping) or not isinstance(bonds, list):
        raise ValueError("Invalid Chemvas file.")
    total = len(atoms) + len(bonds)
    for key in (
        "ring_fills",
        "notes",
        "marks",
        "arrows",
        "ts_brackets",
        "shapes",
        "orbitals",
        "images",
    ):
        records = state.get(key, [])
        if isinstance(records, list):
            total += len(records)
    return total

# ADR 0080: Preserve native chemistry across clipboard edits

- Status: Accepted, extended by [ADR 0081](0081-native-clipboard-scope.md)
- Date: 2026-12-13

## Problem

The editor draws fractional native bonds with integer model orders. A contracted
node can look like plain text when its meaning is a nested fragment. Copying
the displayed graph alone changed 1.5 to 2 and 2.5 to 3. Pasting a contracted
OMe into a preserved document made the next native save fail.

## Decision

The version 3 clipboard envelope may carry an optional `native_structure`.
It stores fractional orders by endpoint pair with the original solid display
flag, and single-port definitions by atom ID. Local atom indices and offsets
describe the nested graph. No raw XML or source file path travels with it.
Readers enforcing the previous closed whitelist refuse the extended payload.
Plain selections retain their old shape. Version 2 cannot carry this extension.

Optional `atom_attributes` and `bond_attributes` maps use the same atom IDs
and canonical endpoint pairs, even on graphs with only integer orders.
An absent `NumHydrogens` differs from an explicit integer zero. Counts are
bounded to 0–255. The only descriptor fields are atom `AS`, bond `BS` and
their respective `CIP` values. A definition can carry these descriptors in
`node_attributes` and `edge_attributes` keyed by local array index.

Copy and save distinguish explicit hydrogens from computed stereo
descriptors. A common translation preserves both. A local change to a
bond order or charge clears inherited hydrogen counts at the affected
atoms. The selection boundary also affects the atoms that lose a bond.
An edit that could change stereochemistry invalidates descriptors across
the affected component on copy or fragment on save. An unchanged nested
definition retains its internal hydrogen counts.

New and edited native labels share one writer. Neutral OH and NH2 labels
supply an element and an explicit hydrogen count. A conflicting retained
element, hydrogen count or node type stops transfer before Cut. A contracted
node with its own definition keeps that definition. Pasted charge marks
join the baseline as unbound marks so saving them for the first time
preserves descriptors and later charge edits invalidate them.

The domain validates references, orders, sizes, coordinates and connectivity.
Before publishing a native payload, Copy replays the encoded selection
through the regular paste transaction on a temporary blank canvas. Failure
leaves the clipboard, live document and history unchanged. An existing
destination can still impose additional constraints, so Paste also checks
the actual destination. Paste uses fresh native IDs and the destination color table, then serializes the candidate
in memory to check the complete destination. In a working drawing,
a synthetic source owns only pasted structures and their connected atoms.
The native writer handles those components and their attached marks.
Other components keep the working writer's label and projection rules.
The combined page remaps IDs and references, fonts, colors and paint order.
Chemvas retains the full editable drawing in its embedded snapshot.
The paste history command restores the previous source bindings on undo.

A retained element and a plain element label must agree even when the
node has no hydrogen count. An intentional label edit can supply a new
identity. When an edit clears inherited hydrogens, the original display
text alone cannot reinstate them on the next transfer. For neutral OH
and NH2, the writer checks the total incident bond order before inferring
hydrogens, including after a retype. A double bond or two single bonds
prevent inference and stop transfer before Cut.

A bond can move an entire working component into the native writer.
Check the resulting component before recording such a connection. A
refusal leaves both structures editable and the previous undo step intact.
Overlaps confined to the working drawing follow its own drawing order.
The native order checks still cover overlaps with retained chemistry.

The clipboard source is temporary. Once no bound atom survives, the
working drawing can be exported as MOL again. Undoing the deletion
restores the native export restriction. Imported native documents retain
their independent preservation requirements.

Pasted groups have an assigned identity before recording. Replaying them
does not allocate an ID or mutate the command. When every command in a
paste is covered by the document savepoint and rollback fully succeeds,
the history service retains the step for retry. Group creation that still
needs to allocate an identity keeps its conservative failure behavior.
The integration test in `tests/test_group_note_selection_integration.py`
checks failed selection expansion followed by a successful redo.

## Verification and limits

`tests/test_native_clipboard_attributes.py` covers native-only save, repeat
copy, undo, nested and charged graphs, selection boundaries and malformed
attribute records.

`tests/test_native_structure_clipboard.py` checks native-only XML, repeated
paste, history replay, publication failure and refusal before Cut. One-port
neutral definitions support up to 512 nodes and 1024 bonds. Multiple ports,
nested electronic annotations and mixtures with raster projections require a
separate selection or an expanded structure. Nested chemistry and geometry
are retained. Typography uses the destination's label defaults.

# ADR 0086: Preserve meaning across edits and transfers

- Status: Accepted
- Date: 2026-12-13
- Extends [ADR 0085](0085-native-edit-validation.md)

## Problem

A query can change meaning when copied even if every token survives. In a
six-membered ring, copying an atom and both its neighbours retains its two
bonds but opens the ring. An "As Drawn" ring query now describes a chain.
Unsupported attributes can also be lost when Cut removes the original.

Adding a second bond to an explicit OH or NH2 used to clear the stored
hydrogen count while leaving the text unchanged. The resulting drawing
could be saved and then fail the next copy.

## Decision

Classify native attributes before transferring a selection. Carry supported
values through the typed clipboard format and reject unsupported chemistry
or display information before Cut. Check ring-dependent queries against the
graph retained by the selection.

Check explicit hydrogen labels against the chemical bond orders in the
candidate XML. This includes fractional orders that the canvas represents
as single bonds. A first single bond can retain the label. When a change
would contradict the label, ask the user to choose the element and charge
explicitly. The writer applies the same rule to non-interactive edits.
Leave intact contracted definitions and their attachment metadata alone.

Run validation inside the edit transaction so refusal restores the previous
drawing and Undo history. Reject unsupported insertions at their origin.
Keep an independent check at save time for callers that supply snapshots.

Structural additions also check page composition. Keep native Z ranks in
the exported XML. When comparing a replay, two solid strokes with identical
ink and opacity can exchange order where they join at the same atom.
Crossings, differing colours and interleaved artwork still require a
reproducible order. Recheck the file after restoring the embedded snapshot.

## Verification

Exercise both opened and pasted structures, refusal before clipboard
replacement, saved XML, reconstruction, and a second copy. In particular
`test_native_hydrogen_edits.py` checks six growth tools, explicit relabelling
and first attachment. These checks do not infer a chemical structure from
arbitrary text.

# ADR 0080: Preserve native chemistry across clipboard edits

- Status: Accepted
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

The domain validates references, orders, sizes, coordinates and connectivity.
Copy refuses unsupported definitions before Cut deletes anything. Paste uses
fresh native IDs and the destination color table, then serializes the candidate
in memory to check the complete destination. A working document receiving this
data uses the existing preserved CDXML save path. Source changes join the graph
history command so undo restores the previous save path and source bindings.

Pasted groups have an assigned identity before recording. Replaying them
does not allocate an ID or mutate the command. When every command in a
paste is covered by the document savepoint and rollback fully succeeds,
the history service retains the step for retry. Group creation that still
needs to allocate an identity keeps its conservative failure behavior.
The integration test in `tests/test_group_note_selection_integration.py`
checks failed selection expansion followed by a successful redo.

## Verification and limits

`tests/test_native_structure_clipboard.py` checks native-only XML, repeated
paste, history replay, publication failure and refusal before Cut. One-port
neutral definitions support up to 512 nodes and 1024 bonds. Multiple ports,
nested electronic annotations and mixtures with raster projections require a
separate selection or an expanded structure. Nested chemistry and geometry
are retained. Typography uses the destination's label defaults.

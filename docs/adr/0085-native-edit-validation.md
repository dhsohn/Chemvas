# ADR 0085: Validate native edits before committing history

- Status: Accepted, extended by [ADR 0086](0086-native-transfer-and-edit-safety.md)
- Date: 2026-12-13
- Extends: [ADR 0084](0084-live-native-references.md)

## Problem

A cut could remove an atom still named in a bracket or a reaction map.
The native writer could also reject a connection to a contracted group
after the user had already made further edits. The same operation on a
pasted structure was refused during the edit. The original XML can still
hold an isotope or an attachment order that a label change has discarded.

## Decision

Use the current drawing to decide which native references survive an edit.
Check an entire proposed removal before changing the clipboard or document.
Keep an independent check at serialization for callers outside the editor.
Refuse a broken reaction mapping rather than guessing a new atom pair.

For supported editing tools, build the candidate XML tree before committing
the history command. Opened files defer page stacking checks to save.
Pasted components use the mixed page projection during editing. A refused edit leaves the
previous Undo step available. Keep source attributes for Undo and exclude
obsolete properties from live checks after an element change.

The version 3 clipboard accepts a limited set of Substituents, RingBondCount
and Unsaturated values. Reject unsupported values and partial query sites
before a cut. Older readers can reject the additional fields.

## Verification and limits

The tests in `test_native_reference_integrity.py`, `test_native_direct_edits.py`
and `test_native_query_transfer.py` exercise bracket and reaction references,
retagged atoms, unsupported connections, query transfer and Undo.
The checks do not assign new attachment ports or merge independent native
fragments. They do not infer reaction mapping or chemical validity.

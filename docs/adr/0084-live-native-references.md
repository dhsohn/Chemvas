# ADR 0084: Check native references against the live drawing

- Status: Accepted, extended by [ADR 0085](0085-native-edit-validation.md)
- Date: 2026-12-13
- Extends: [ADR 0083](0083-native-selection-identities.md)

## Problem

Chemvas keeps the imported XML so that it can preserve native information
and undo edits. A reference in that XML can belong to a deleted bond or
a retyped atom. Checking only the selection cannot distinguish a deleted
owner from an unselected one. Discovering a broken attachment at save time
can force the user to undo later work.

## Decision

Before Cut changes the clipboard and before a delete operation mutates the
drawing, check the proposed removal, including incident bonds. A surviving
special node may require its attachment order. A surviving bond may refer
to a crossing or a circular ordering. Removing both owner and target in
one selection does not leave a dangling reference. Keep the writer's
independent final validation for documents from other paths.

For transfer, distinguish live group members and bond owners from the
original XML inventory. Check completeness against the current drawing
before narrowing it to the selection. When a new branch invalidates a
circular ordering, a partial copy need not carry the old neighbors.
Keep the original source available for Undo.

## Verification and limits

Exercise direct and pasted drawings, partial and whole selections, Undo,
Redo and saved documents. Check that a refused Cut leaves the clipboard
and drawing intact. The checks cover these native references and do not
guarantee that every edited drawing can be represented in CDXML.

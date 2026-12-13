# ADR 0082: Preserve native label intent and bond references

- Status: Accepted, extended by [ADR 0083](0083-native-selection-identities.md)
- Date: 2026-12-13
- Extends [ADR 0081](0081-native-clipboard-scope.md)

## Problem

An OH label without an explicit hydrogen count could lose its native
representation when copied alone. Adding an unrelated atom with an explicit
count changed the result. A second problem affected bonds whose circular
order referred to IDs that are reassigned on paste and page assembly.

## Decision

The optional `native_labels` list identifies selected atom IDs whose labels
require native output even without a stored hydrogen count. Validate the
label against its element and bonds before restoring an omitted count.
Derive native ownership from surviving records and their connected
components each time the selection changes.

Allow `Display2` and `BondCircularOrdering` in clipboard bond attributes.
Encode each ordered neighbor as a local atom pair. Require every other
bond at either endpoint exactly once, with a maximum of 16 entries.
Resolve pairs on paste and remap bond IDs again during page assembly.
Unsupported records must fail validation before Cut removes the selection.

## Verification and limits

`tests/test_native_label_transfer.py` checks standalone and mixed labels.
`tests/test_native_bond_clipboard.py` checks invalid records and Cut.
`tests/test_mixed_coordination_transfer.py` follows charged atoms and
ordered neighbors through repeat copy, save, reopen and a second save.
The reader accepts older payloads without these fields. Older readers
can reject payloads containing the new attributes.

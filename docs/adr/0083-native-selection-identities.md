# ADR 0083: Keep native identities distinct during transfer

- Status: Accepted
- Date: 2026-12-13
- Extends [ADR 0082](0082-native-labels-and-bonds.md)

## Problem

Copying the text Ar could lose an explicit atomic number of 18. A selected
stereo group could lose members or merge with another group on paste.
Crossing bonds can refer to a second component that has no other reason
to use the native writer.

## Decision

Use optional, validated clipboard fields to carry source identities. The
`atomic_numbers` map disambiguates a label only when the original element,
symbol and number agree. A working label with the same text still requires
an explicit meaning for standard export.

Keep complete, intact And and Or groups on supported element nodes.
Map each source type and group number to one unused number at the destination.
Numbers range from 1 to 255 within this clipboard contract. Refuse unsupported
or partial groups before Cut. Retyping a member clears its stale attributes.

Store crossing references as local bond pairs and include referenced
components in native serialization. Resolve the pairs on paste and remap
IDs on page assembly. Attachment offsets follow their labeled endpoint
through direction changes and expire when that label changes. An added
neighbor invalidates an incomplete circular order. Deleting referenced
bonds still requires a valid result.

## Verification and limits

- `tests/test_native_argon_transfer.py` checks explicit and ambiguous labels.
- `tests/test_native_bond_clipboard.py` covers group collisions, partial
  selections, malformed records and attachment direction.
- `tests/test_native_transfer_history.py` checks disconnected crossing bonds
  and the saved graph after Undo and Redo.

Older readers may refuse new records. These rules preserve supplied
information and do not calculate stereochemistry.

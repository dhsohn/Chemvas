# ADR 0081: Preserve component ownership and coordination on repeat copy

- Status: Accepted, extended by [ADR 0082](0082-native-labels-and-bonds.md)
- Date: 2026-12-13
- Extends [ADR 0080](0080-native-clipboard.md)

## Problem

Copying several disconnected structures together made all of them subject
to the native writer. A working abbreviation could prevent the entire
selection from transferring. Other selections still transferred but lost
the order of the bonds at a stereocentre.

## Decision

Keep the version 3 selection envelope and extend its validated
`native_structure` record. Readers with the previous closed set of keys
will reject selections using the new fields.

The optional `coordination` map records atom geometry and ordered incident
bonds. Bond references are canonical endpoint pairs, with integer zero
reserved for a vacant slot. The reader checks each nonzero entry against
the atom's incident bonds and rejects duplicates and missing neighbors.
Paste maps the pairs to new bond IDs and page assembly preserves the zeros.
Contracted nodes use their own attachment rules.

A mixed selection may also include `native_atoms`, a list of selected IDs
covering whole components. A native attribute cannot point outside it.
Rendering and editing disconnected working components still follow working
document rules after a second copy. Without this list, the original v3
behavior applies to every atom in a native payload.

Native labels and saves use the same identity and hydrogen checks.
Fractional wedges and hashes keep their chemical order for these checks
even when the editor draws them as single bonds. R1 may label an R query
but cannot silently replace a nitrogen atom. Validate mixed component
edits before recording changes that would prevent the next native save.

## Verification and limits

`tests/test_mixed_coordination_transfer.py` copies working labels and
native stereocentres together, then checks the ordered neighbors after
saving and reopening. `tests/test_native_clipboard_attributes.py` covers
invalid records. `tests/test_native_identity_order.py` covers fractional
bonds and conflicting generic identities. Ordered references are limited
to 16 slots per atom. This transfer preserves existing descriptors and
does not assign new stereochemistry.

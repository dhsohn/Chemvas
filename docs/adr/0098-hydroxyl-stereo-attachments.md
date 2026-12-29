# ADR 0098: Keep hydroxyl groups on stereo bonds editable in CDXML

- Status: Accepted
- Date: 2026-12-29
- Extends: [ADR 0092](0092-cdxml-group-and-wavy-export.md)

## Problem

A drawn alcohol with an explicit OH on a wedge or hash failed CDXML figure
export. The working document could reopen from its snapshot, but its native
CDXML portion could contain an image of the entire connected structure.

## Decision

Reuse the verified OH nickname graph with one oxygen, one attached hydrogen
and one external connection point. Apply the same direction checks as for
the Ph stereo attachment in [ADR 0035](0035-ph-stereo-nickname-attachments.md).
Require an unbound elemental narrow end and OH at the wide end of one
order-1 wedge or hash. Preserve the direction and display of the outer bond.
Keep the restrictions on multiple attachments, charge and radicals.

## Verification and limits

`tests/test_cdxml_ph_stereo.py` checks the oxygen and hydrogen count, the
native bond endpoints, Chemvas reimport and rejection at the narrow end.
These tests do not verify another application's rendering or assign an
absolute configuration.

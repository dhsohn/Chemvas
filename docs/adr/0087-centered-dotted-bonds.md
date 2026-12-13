# ADR 0087: Preserve directed and centered CDXML double bonds

- Status: Accepted
- Date: 2026-12-13

## Problem

A dotted double bond can carry a centered position independently of its
chemical order. Treating that position as the default side moved a stroke
onto the bond axis. Neighbours could also reverse an explicitly positioned
bond. The [direction tests](../../tests/test_native_bond_direction.py)
compare the visible axes with the caption clearance check.

## Decision

Represent an explicitly centered dotted pair as `dotted_double_center` in
the [document model](../../app/chemvas/domain/document/schema.py).
The model still draws two lines for order 1.5. The native source retains
the fractional order. Keep the existing drawing tool cycle for new bonds.

Interpret Left and Right relative to the directed endpoints. With automatic
placement, allow bonded neighbours to influence the side. Preserve this
distinction when copying so the paste writer cannot freeze an automatic
position to Left. When the source requests automatic placement, store a
user's explicit Left selection as `double_left`. Returning to `double`
restores the original automatic placement. The two choices can look the
same until a neighbour moves. Older readers that restrict styles to a fixed list may
reject a snapshot containing either new style.

## Verification

Run `make check`, including the direction tests above and
[the native bond policy tests](../../tests/test_native_bond_policy.py).
These checks cover placement in Chemvas and its native XML. They do not
establish how other editors choose an automatic side in a fused ring.

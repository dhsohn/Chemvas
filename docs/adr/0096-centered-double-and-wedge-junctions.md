# ADR 0096: Centered double bonds and wedges meet the bonds beside them

- Status: Accepted
- Date: 2026-12-26
- Extends: [ADR 0046](0046-common-native-bond-rendering.md)

## Problem

ADR 0046 ends the secondary stroke of a double bond at the bisector of the
adjacent bond. Its native witness covered double bonds in rings, where the other
stroke lies on the axis and reaches the atom. A centered pair has no stroke on
the axis, so in every carbonyl both strokes stopped short of the carbon and the
C=O seemed to float above the chain. The two single bonds at that carbon counted
the C=O as a third bond and left out their mitre, which showed as a notch
between the strokes.

The wide end of a wedge was always cut square. At a carbon with a further bond,
such as the CH2OH of a sugar, one corner stuck out past the next bond.

Schemes in two published papers show both strokes of a C=O
running on to the neighboring bonds and the corner closed between them.

## Decision

Both strokes of a centered double bond end on the center line of the nearest
bond on their side. A side without a bond keeps its square end at the atom. The
rule applies to every centered pair: acyclic and ring bonds, and the plain, bold
and dotted variants. The strokes beside an axis stroke keep the bisector.

A centered double bond and a crossed one no longer count as a bond through the
atom when the outlines of its other bonds are joined, so those close the corner.

Each wide corner of a wedge ends on the nearest bond on its side. With none
there it ends on the line of the bond opposite, carried past the atom, so the end
of the wedge continues the edge of the next bond. A free end stays square, and an
end at a label is still trimmed by the label.

`meeting_cotangent` is the one formula behind both. It is exact while the bonds
are within 150 degrees of each other. Beyond that the crossing would run away
along the bond, so the reach falls back to zero at 180 degrees. The neighbor
nearest the bond is chosen first, so a straighter one on the same side does not
change the end. On a wedge the reach is bounded at acute angles as well, and on a
wedge only a few points long both corners are held back by one factor.

In a ring drawn in perspective the strokes are projected first and then meet the
neighbors on the page, because projection skews the offset between them.

Whether a double bond is centered depends on the element at its far end and on
whether it lies in a ring. A label change therefore also refits the bonds at the
other atom of each double bond, and closing or opening a ring refits the bonds at
both atoms of every double bond.

The caption clearance estimate uses the same rule for `DoublePosition="Center"`.
Atom coordinates, bond records and the exported CDXML do not change. Existing
documents show the new ends when they are drawn.

## Verification and limits

`tests/test_bond_junctions.py` checks the ends against the neighbors' center
lines at bond lengths 20, 40 and 90, the closed corner, nearly straight
neighbors, stereo export, and that relabelling, restyling, undo and redo match a
reopened document. Rendered files were compared by eye with the printed schemes.
No native SVG of an acyclic C=O was measured. Hash bonds and triple bonds keep
their previous ends, and the caption clearance estimate still takes the wide end
of a wedge as square.

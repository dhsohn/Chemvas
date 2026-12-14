# ADR 0089: Space attached marks around multicharacter atom labels

- Status: Accepted
- Date: 2026-12-14

## Problem

An atom label can extend farther from its anchor on one side than on the
other. In a left-facing `H3N+`, the hydrogen and subscript occupy space to
the left of the nitrogen. A charge placed at the usual distance from the
anchor can land on the label even when it clears every bond. The existing
`charge-bond-overlap` warning covers only the bond collision.

## Decision

When [`compose-document`](../AGENT_CLI.md) creates an attached charge or
radical mark on a multicharacter label, it measures the geometry offscreen.
If the mark needs more room, the command moves it farther from the atom
along the same ray. This placement applies only to new marks. It leaves
existing documents unchanged.

[`check-layout`](../AGENT_CLI.md) adds `charge-atom-overlap` alongside
`charge-bond-overlap`. It checks the painted strokes of an attached plus
or minus sign against any atom label, including the label of the atom
that owns the sign. The existing intersection thresholds apply.

## Verification and limits

Compose and render a left-facing `H3N+` and verify that the plus clears
the label. Check documents with a sign overlapping its own label and
with a sign overlapping a neighboring label. Both should produce
`charge-atom-overlap`. A narrow gap alone should produce no such warning.

Moving a mark outward can bring it closer to another object. Composition
does not guarantee an overlap-free drawing, and the warning does not
measure minimum clearance.

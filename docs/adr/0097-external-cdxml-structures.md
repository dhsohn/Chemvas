# ADR 0097: Preserve external CDXML structures during drawing edits

- Status: Accepted
- Date: 2026-12-29

## Problem

External CDXML can specify a molecular graph without positions. Positioned
drawings can also contain alternatives, multi-center attachments and bond
orders outside the editor's integer model. Opening these as ordinary atoms
and bonds would lose information on the next save.

## Decision

Use the existing standard depiction checks to generate positions for an
eligible graph without coordinates. A partial set of coordinates remains
an error. For a single flat fragment with distinct IDs within each type and
only recognized fields, resolve overlapping atom and bond IDs by renumbering
atoms and updating the endpoint references. Keep bond ordering intact.

Keep special orders and node attributes in the native XML. Use the canvas
model for positioning and the retained order for drawing. Reject clipboard
transfers that would silently discard the order or a node definition.
Nested alternative fragments share the owner's paint rank when omitted.

## Verification and limits

`tests/test_cdxml_external_variants.py` saves and reopens the native XML
without a Chemvas snapshot and checks invalid inputs. The cut tests in
`tests/test_native_query_transfer.py` check that a refused transfer leaves
the selection and system clipboard intact. The canvas uses approximate
orbital shading and simplified strokes. This decision provides drawing
support and does not add query evaluation or chemical valence inference
for these orders.

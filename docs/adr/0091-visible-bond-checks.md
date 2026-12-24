# ADR 0091: Check molecular geometry against visible bonds

- Status: Extended by ADR 0095
- Date: 2026-12-22

## Problem

A [graph patch](../../tests/test_document_patch_cli.py) can place two
bonded atoms at the same point. A collision scan has no stroke to test
after the edge collapses. In a figure, that can hide an atom entirely.

## Decision

[Composition](../../app/chemvas/features/document_composition/service.py)
and [graph patches](../../app/chemvas/features/document_patch/service.py)
reject a new zero-length bond in the final model. Compare unordered
endpoint IDs before and after a patch so intermediate edits can move
through the same point and a damaged document can still be repaired.

[Layout QA](../../app/chemvas/ui/export/layout_qa_service.py) compares
the model with visible strokes and fills. Report coincident atoms,
collapsed edges, edges without ink and implicit carbons hidden between
opposite plain single bonds. Check bonds on the same ray from a shared
atom for overlap. Preserve the exemption for ordinary junctions.

## Verification and limits

[Geometry tests](../../tests/test_layout_qa_service.py) cover missing
graphics, clipped polygons, coincident positions and collinearity.
[CLI checks](../../tests/test_document_layout_check_cli.py) verify warning
status and the containment-only scope of `--sheet-only`. These checks
cannot judge stereochemical intent or legibility at final print size.

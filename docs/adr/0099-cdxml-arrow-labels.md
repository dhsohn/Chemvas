# ADR 0099: Export reaction conditions as editable CDXML captions

- Status: Accepted
- Date: 2026-12-29

## Problem

At revision 69eec88a, both the arrow check in `cdxml_graphics.py` and the
role check in `export_cdxml.py` refused labelled reaction arrows. A single
condition therefore blocked a whole sheet even when the arrow strokes and
all text runs had supported representations.

## Decision

Use the visible child text items produced by `ArrowRenderer` as the source
of glyphs and placement. Validate both the owning arrow and the child sides
before applying the existing note formatting checks. Emit page text using
the same baseline, script, font and colour mapping as notes. This keeps the
conditions editable without introducing a new reaction schema. The working
document snapshot still owns the original attachment and multiline source.

## Verification and limits

`tests/test_arrow_export_workflows.py` checks sheet and selection exports,
two sides, blank lines, subscripts, visible text counts and snapshot reload.
Missing, duplicate, orphaned or unsupported labels fail before writing.
The native figure represents the shaft and head as grouped lines and the
conditions as separate captions. Moving the group alone in another editor
does not move the captions. No ChemDraw round trip was run for this change.

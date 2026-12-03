# ADR 0077: Retire the unused text presets

- Status: Accepted
- Date: 2026-12-03

## Problem

The desktop style controllers implemented three named text presets, ACS, Paper
Thin and Paper Bold. Only tests selected them. The document stores individual
style values, so reading an existing drawing does not require a preset name.

## Decision

Remove the preset dispatcher and the three preset implementations. Keep the
individual formatting operations and the document fields they edit. Arrow
appearance presets belong to the arrow tool and have their own controls.

## Verification and limits

The note appearance and arrow-label tests exercise individual formatting
changes, undo and saved document styles.

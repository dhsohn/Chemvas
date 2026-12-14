# ADR 0088: Show isolated carbons in CLI-composed documents

- Status: Accepted
- Date: 2026-12-14

## Problem

A composition with a single carbon and no bonds, such as
`{"id": 0, "element": "C", "x": 230, "y": 180}`, composed without error. The
canvas draws a carbon without `explicit_label` as an implicit vertex, so
nothing was visible: `render-document` failed with "There is nothing to
export", and a `formal_charge` or `radical_electrons` value left only a
floating mark. In a larger composition the carbon could vanish silently. The
omitted field and an explicit `false` were stored identically, so the intent
could not be recovered later.

## Decision

`compose_document_state` in
[the composition service](../../app/chemvas/features/document_composition/service.py)
takes a keyword `show_isolated_carbons`, which defaults to `False`. Without it,
every atom is stored as written, so other callers and tests are unchanged.

When it is true, a carbon that has no bond and omits `explicit_label` is stored
with `explicit_label: true`. Only the omission counts: an explicit `false` stays
hidden, an explicit `true` stays shown, and bonded carbons and other elements
keep their defaults. The label is the element symbol; no hydrogens are
inferred or added.

The `compose-document` command in
[the bootstrap wrapper](../../app/chemvas/bootstrap/document_composition.py)
passes `True`. The command is the only caller that does.

## Verification

[The CLI tests](../../tests/test_cli_isolated_carbon.py) cover rendering,
inspection, mixed bonded and isolated atoms, charge and radical fields, and the
explicit flags. `tests/test_isolated_carbon_visibility.py` still composes with
the default. Run `make check`.

## Limits

An isolated carbon in an existing document is not changed, and neither are
patches or the desktop editor. A caller that wants a hidden isolated carbon
must write `explicit_label: false`.

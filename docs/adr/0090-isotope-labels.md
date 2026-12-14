# ADR 0090: Represent isotopes as explicit atom labels

- Status: Accepted
- Date: 2026-12-14

## Problem

Composition and graph patches store an atom's label in `element`. Automation
needs a numeric mass it can inspect and change. Reading a numeric prefix alone
would also classify custom labels such as `13CH3` as single isotopes.

## Decision

[The domain parser](../../app/chemvas/domain/isotopes.py) matches the whole
label. [Composition](../../app/chemvas/features/document_composition/service.py)
and [graph patches](../../app/chemvas/features/document_patch/service.py) store
one explicit label with a superscript mass, including `²H` and `³H` for `D` and
`T`. Inspection splits that label into an element symbol and integer mass.
Only `update_atom` accepts zero to clear the mass.

Isotope labels align on the base element symbol. The superscript mass shifts
away from the incoming bond. When a double bond omits `style`, composition
uses `double_center` if both ends are labeled, at least one label is a pure
isotope and at least one endpoint has exactly one neighbor. This centers the
two strokes on the element symbols in `¹³C=¹⁸O`. Explicit styles always win.

New CDXML exports write native `Element` and `Isotope` attributes for pure
isotope labels, including carbon, and superscript only the mass in the
isotope label. On import, a native mass supplies the label when text is
absent or just the element symbol. Custom text stays intact. Moving the atom
preserves the original XML label and mass. Retyping it as a plain element
drops the old mass.

## Verification and limits

- [CLI input tests](../../tests/test_cli_isotope_input.py) cover normalization,
  inspection, conflicting input and mass removal. Validation does not check
  whether a nuclide exists.
- [Export tests](../../tests/test_isotope_export.py) check XML attributes, text
  runs, charged atoms and rejection of partial matches.
- [Native document tests](../../tests/test_native_isotope_labels.py) cover moving,
  saving, reopening and retyping atoms. Native clipboard restrictions remain
  unchanged. These tests do not establish rendering in ChemDraw.

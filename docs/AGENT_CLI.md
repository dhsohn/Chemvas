# Chemvas agent CLI

[한국어](AGENT_CLI.ko.md)

Chemvas provides a headless CLI for automating document operations without launching a graphical Qt window. Automation scripts and external tools can programmatically inspect, compose, patch, validate, and render documents.

## Command Workflow

```mermaid
flowchart LR
    compose["compose-document<br/>Composition v1–v3 JSON"] --> doc[("scheme.cdxml")]
    template["insert-template"] --> doc
    desktop["Desktop app<br/>File ▸ Save"] --> doc
    doc --> inspect["inspect-document<br/>exact SHA-256 + atom IDs"]
    inspect --> patch["apply-patch<br/>Graph Patch v1"]
    inspect --> layout["layout-document<br/>scheme layout"]
    patch --> revised[("new .cdxml")]
    layout --> revised
    revised --> check["check-layout<br/>warnings, exit 0/1/2"]
    revised --> render["render-document<br/>SVG · PDF · PNG"]
```

All CLI operations enforce explicit validation contracts:
- **Non-destructive output** — Commands with `--output` create a new file atomically and never overwrite an existing path.
  If the volume supports neither hard links nor exclusive rename, the error identifies the destination.
  Create the file on another volume and copy it afterward. See [ADR 0079](adr/0079-exclusive-publication.md).
- **Pure Inspection**: `inspect-document` and `check-layout` output structured JSON reports without writing any files to disk.

## Headless document composition

Generate valid, editable `.cdxml` documents from structured JSON manifests:

```bash
chemvas compose-document scheme.json --output scheme.cdxml
```

The optional `images` array embeds PNG/JPEG rasters alongside native canvas objects. Paths are relative to the manifest file (see [Image Objects](IMAGE_OBJECTS.md)).

### Minimal Composition Example

```json
{
  "format": "chemvas-document-composition",
  "version": 1,
  "atoms": [
    {"id": 0, "element": "O", "x": 72.0, "y": 72.0,
     "explicit_label": true, "formal_charge": -1},
    {"id": 1, "element": "P", "x": 92.0, "y": 72.0,
     "formal_charge": 1}
  ],
  "bonds": [{"a": 0, "b": 1, "order": 1}],
  "notes": [
    {"text": "Condition", "x": 64.0, "y": 108.0,
     "style": {"font_size": 12, "font_weight": 700,
               "italic": false, "color": "#245caa"}}
  ]
}
```

![The minimal composition rendered: an O⁻–P⁺ bond above a bold blue "Condition" note](images/cli-compose.png)

- **Atoms**: IDs must be sequential starting from 0. Optional fields: `color`, `explicit_label`, `isotope`, `formal_charge`, `radical_electrons`.
  `compose-document` shows a carbon that has no bond and omits `explicit_label` (it is written as the label `C`, with no inferred hydrogens). Set `"explicit_label": false` to hide it on purpose. Bonded carbons stay unlabeled by default. See [ADR 0088](adr/0088-cli-isolated-carbon.md).
  A new charge goes to the upper right of its atom unless a bond lies within 45 degrees of that direction. It then takes another free side, outside the ring for a ring atom. A single minus sits beside the top of a one-letter label, or at another corner when that place is taken.
  For multicharacter labels such as a left-facing `H3N+`, `compose-document` measures the label and mark offscreen. If a new attached charge or radical needs more room, the command moves it farther from the atom in the same direction. The command leaves marks in existing documents in place. Other overlaps can still occur. See [ADR 0089](adr/0089-cli-attached-annotation-spacing.md).
  A label that includes hydrogens, such as `NH2` or `OH`, should normally omit `explicit_label`. The renderer then orients it (`H2N`) and anchors the element, so the bond stays visible; with `"explicit_label": true` the label is centred on the atom and can hide its bond.
  Charge and radical fields are flat integers on the atom. A visible group such as an ammonium substituent is an explicit label plus a separate charge: An explicit label such as `NH3` is one label on one atom, drawn with a separate `+` mark when `formal_charge` is 1. Chemvas does not infer or add hydrogen atoms from the label; the graph has no H atoms for it, and the label is only what is shown. See the atom shapes under "Inspecting IDs for Patching".
- **Bonds**: Specifies connections between atom IDs (`a`, `b`) with `order` (1, 2, 3), optional `style`, and optional `color`. `order` is authoritative for bond multiplicity; `style` only chooses the drawing and defaults to `single`, `double` or `triple` from the order. Valid styles by order:
  - any order: `single`, `bold_in`, `bold_center`, `bold_out`. `single` is valid for order 2 or 3, e.g. an inserted benzene ring has only three double bonds: those three are order 2 with style `single`, and the other three ring bonds are order 1.
  - order 1 only: `wavy`, `hash_plain`, `wedge`, `hash`, `dotted`.
  - order 2 only: `double`, `double_center`, `double_outer`, `double_left`, `double_either`, `dotted_double`, `dotted_double_center`, `dotted_double_outer`.
  - order 3 only: `triple`.
- **Notes & Runs**: Notes accept either plain `text` or rich-text `runs`:

```json
{
  "x": 64, "y": 108, "style": {"font_size": 12},
  "runs": [
    {"text": "TS", "style": {"font_weight": 700, "italic": true}},
    {"text": "2", "style": {"vertical_align": "sub"}},
    {"text": "‡", "style": {"vertical_align": "super", "color": "#075CAD"}}
  ]
}
```

- **Transition State Brackets**: Specify bracket kind and bounding coordinates:

```json
{"bracket_kind": "square_pair", "left": 40, "top": 40, "right": 160, "bottom": 120}
```

Supported kinds: `square_pair`, `parentheses_pair`, `braces_pair`, `square_left`, `parenthesis_left`, `brace_left`, `dagger`, and `double_dagger`.

### Isotope labels

For carbon-13, use this entry in the `atoms` array of `compose-document`:

```json
{"id": 0, "element": "C", "isotope": 13, "x": 72.0, "y": 72.0, "explicit_label": true}
```

`compose-document` and Graph Patch `add_atom` accept a positive integer `isotope` with a single element symbol. Chemvas does not check whether that isotope exists. You can also set `element` to `13C`, `[13C]` or `¹³C`. If you supply both forms, the masses must agree. Isotopes always display explicitly with a superscript mass. `D` and `T` normalize to `²H` and `³H`.

`inspect-document` reports `"element": "C", "isotope": 13` for this atom. In `apply-patch`, use `update_atom` with `"changes": {"isotope": 14}` to change the mass or `"changes": {"isotope": 0}` to clear it. Only updates accept zero. Inspection omits `isotope` after clearing.

New CDXML exports write `Element="6" Isotope="13"` for carbon-13. Only a complete single-isotope label qualifies. Chemvas does not infer isotopes from custom text such as `13CH3`. Native clipboard restrictions still apply. See [ADR 0090](adr/0090-isotope-labels.md).

Automatic OH labels in external CDXML retain the oxygen isotope mass. Figure output supplies missing charge signs and radical dots when no linked graphic or inline symbol represents them. `inspect-document` counts one and two unpaired electrons for native `Doublet` and `Triplet` respectively.

`compose-document` and `apply-patch` reject newly collapsed bonds in the final state. You can still open and repair an existing drawing with such an edge. See [ADR 0091](adr/0091-visible-bond-checks.md).

### SMILES molecules (version 3)

Composition version 3 accepts everything version 2 accepts and adds `molecules`. Each entry draws one SMILES string, so the composition needs no atom coordinates:

```json
{
  "format": "chemvas-document-composition",
  "version": 3,
  "molecules": [
    {"smiles": "N[C@@H](Cc1ccccc1)C(=O)O"},
    {"smiles": "C/C=C/C(=O)O"}
  ]
}
```

```bash
chemvas compose-document molecules.json --output molecules.cdxml
```

- `atoms` and `bonds` may be omitted when `molecules` is not empty. Versions 1 and 2 reject `molecules`.
- `x` and `y` together give the centre of the bounding box of a molecule's atom coordinates. Give them for every entry or for none. Without them, the molecules run left to right in input order on the `y = 0` midline, centred on `x = 0`, with two bond lengths between their labels or bonds.
- Molecule atoms follow the explicit `atoms` in SMILES atom order with contiguous ids, and molecule bonds follow the explicit `bonds`. Explicit bonds cannot connect to molecule atoms. The atom and bond limits apply to the totals. A composition holds at most 64 molecules, and a SMILES string at most 1,000 characters.
- Bonds are drawn in Kekulé form at `settings.bond_length_px`. Defined stereocentres get wedge or hash bonds, and double bond geometry follows the SMILES. Heteroatom labels show their hydrogens (`NH2`, `OH`) without `explicit_label`, chain carbons are unlabelled, and an isolated carbon shows its hydrogens (`CH4`). Charges and radicals become attached marks. Isotopes use the isotope label; an isotopic atom whose label would hide hydrogens, such as `[15NH2]`, is rejected. Documents reserve `OH`, `NH2` and `SH` for neutral groups on one single bond, so a charged, radical or double-bonded terminal group is written hydrogens first (`H2N`, `HO`) and turned to face its bond; such a group between two or more bonds, as in `C1CC[NH2+]CC1`, is rejected.
- Each molecule has a fixed set of candidate drawings. The command keeps the one with the fewest layout warnings, so the same input gives the same output.
- Before writing, the command rebuilds each molecule from the drawn labels, marks, bond orders, wedge and hash styles and coordinates and compares it with the SMILES. A mismatch exits with status `2` and writes nothing.
- Empty or unparsable SMILES, CXSMILES extensions, atom-map numbers, dummy and query atoms, dative and other unsupported bonds, and non-tetrahedral stereo are rejected without writing a file.

The report then contains a `molecules` array with each entry's `index`, `smiles`, `first_atom_id`, `atom_count`, `bounds` after placement and `unspecified_stereo`. `unspecified_stereo.atoms` lists the stereocentres that the SMILES leaves undefined; they are drawn with plain bonds. `unspecified_stereo.double_bonds` lists the atom-id pairs of double bonds with undefined geometry; their plain drawing still looks like one isomer. The desktop app has no SMILES field. See [ADR 0094](adr/0094-smiles-molecules-in-compositions.md).

## Headless layout diagnostics

Validate layout geometry, boundary containment, and overlapping elements:

```bash
chemvas check-layout scheme.cdxml > layout-report.json
```

Common diagnostic codes reported:
- `text-text-overlap`: Overlapping text notes, atom labels, or arrow labels.
- `text-arrow-overlap`: Text colliding with arrow strokes, including standalone notes crossing plain, bold or dashed lines.
- `text-bond-overlap` / `atom-bond-overlap`: Text or atom labels colliding with molecular bonds.
- `coincident-atoms` reports distinct atoms at the same coordinates.
- `zero-length-bond` reports an edge with coincident endpoints.
- `invisible-bond` reports distinct endpoints with no painted stroke or fill.
- `hidden-carbon` flags an implicit carbon hidden between two straight, plain single bonds. Bend the chain or label the atom.
- `obscured-bond` reports a bond whose own endpoint label hides most of it. The check measures the painted ink along the axis between the two atoms. It warns when less than 30% of that axis carries ink and one endpoint label hides at least half the bond. For a hydride label such as `NH2` or `OH`, omit `explicit_label` so the label turns toward the bond, or type it as `H2N` or `HO`. Otherwise lengthen the bond. A bond with no ink is reported only as `invisible-bond`, and dotted bonds are not checked.
- `overvalent-atom` reports an atom whose bond orders exceed the editor's conservative valence limit for its element and charge, for example a carbon whose bond orders sum to 7. Aliases, including explicit labels such as `NH2`, are exempt, and so are radicals, metals, hypervalent elements, atoms bonded to an alias or metal, and atoms with dotted bonds. A clean report does not prove the chemistry correct.
- `uneven-bond-length` reports a bond shorter than 0.4 or longer than 2 times the median length of the non-dotted bonds in its connected structure. A structure needs at least 5 such bonds before it is compared. Only acyclic bonds and bonds of isolated rings of up to eight atoms are judged. Fused, bridged, spiro and larger rings, dotted bonds and structures rotated with the Perspective tool are skipped.
- `bond-bond-overlap` reports each overlapping pair once. Checked pairs include bonds without a shared atom and bonds on the same ray from a shared atom.
- `charge-bond-overlap`: Formal charge marks intersecting adjacent bonds.
- `charge-atom-overlap`: The painted strokes of an attached plus or minus sign overlap an atom label, including the label of the atom that carries the sign. The existing intersection thresholds apply. A narrow gap alone does not trigger this warning.
- `outside-sheet`: Canvas elements extending beyond page boundaries.

For quick sheet boundary checks on complex schemes:

```bash
chemvas check-layout scheme.cdxml --sheet-only > sheet-report.json
```

Exit codes: `0` (clean), `1` (warnings detected), `2` (invalid document or error).

Collision checks use a spatial index of painted bounds, then intersect the actual
painted paths. Sparse figures are checked as a whole without charging for every
possible object pair. Glyph holes and dash gaps do not count as painted overlap.
Ordinary junctions remain excluded.

Resource limits still apply to file size, object count, text shaping, spatial
search, candidate pairs and path complexity. A budget failure returns exit `2`
with an explanation on stderr and no partial JSON report. `--sheet-only` omits
collision, molecular geometry, valence and bond-length checks. Resource limits for building the scene still apply.

## Native ring templates

Insert standardized ring templates via CLI without requiring RDKit:

```bash
chemvas insert-template scheme.cdxml --request ring.json --dry-run
chemvas insert-template scheme.cdxml --request ring.json --output ring-added.cdxml
```

```json
{
  "format": "chemvas-template-insertion",
  "version": 1,
  "source_sha256": "<64 lowercase hexadecimal characters>",
  "ring_size": 6,
  "style": "benzene",
  "position": [200, 120],
  "anchor": {"kind": "free"}
}
```

![The request above applied to the composed document: a benzene ring placed at (200, 120) beside the O⁻–P⁺ pair](images/cli-insert-template.png)

Supported styles: `regular` (sizes 3–12), `benzene`, `chair`, `chair_flip`, and `boat`. Anchors can be `free`, bound to an `atom`, or fused onto a `bond`.

## Headless document rendering

Render publication-ready figures directly to SVG, PDF, PNG, or experimental CDXML without launching the desktop GUI:

```bash
chemvas render-document graph.cdxml --output layout.svg
chemvas render-document scheme.cdxml --output scheme.svg
chemvas render-document scheme.cdxml --output scheme.pdf --width-mm 174
chemvas render-document scheme.cdxml --output scheme.png --dpi 600
chemvas render-document scheme.cdxml --output journal.svg --width-mm 70 --max-height-mm 120
chemvas render-document scheme.cdxml --output readable.svg --width-mm 174 --min-font-pt 6
chemvas render-document scheme.cdxml --output scheme-transparent.png \
  --background transparent
chemvas render-document scheme.cdxml --output scheme.cdxml --cdxml-label-bindings labels.json
```

For SVG, PDF and PNG, single-fragment external molecular CDXML without atom coordinates is laid out through
RDKit during ``render-document``. Coordinates are preserved when every atom
already has ``p``; neutral phenolic oxygens gain literal ``OH`` labels without
moving atoms. See [ADR 0075](adr/0075-standard-cdxml-graph-depiction.md).

- `--dpi`: PNG and PDF resolution. Supported values are `150`, `300` (default), `600` and `1200`; any other value is rejected. SVG ignores it.
- `--width-mm`: Scales the figure to fit specific column widths (e.g., 84 mm for single column, 174 mm for double column).
- `--min-font-pt`: Ensures rendered font sizes (including subscripts) remain readable.
- `--max-height-mm`: Rejects figures exceeding vertical layout limits.
- `--cdxml-label-bindings`: CDXML only. Reads a strict JSON sidecar, bound to the exact input bytes by SHA-256, that states the meaning of drawn `Ar` and `Hᵃ` labels; see [CDXML_EXPORT.md](CDXML_EXPORT.md). Any malformed, unbound or mismatched binding is refused before output.

## Graph Patch v1

Inspect stable atom IDs and apply targeted graph mutations without rewriting the entire document:

```bash
chemvas inspect-document ring-added.cdxml > inspection.json
chemvas apply-patch ring-added.cdxml patch.json --dry-run
chemvas apply-patch ring-added.cdxml patch.json --output revised.cdxml
```

Example patch reducing a double bond and adding a carbonyl group:

```json
{
  "format": "chemvas-graph-patch",
  "version": 1,
  "source_sha256": "<64 lowercase hexadecimal characters>",
  "operations": [
    {"op": "update_bond", "a": 2, "b": 3,
     "changes": {"order": 1, "style": "single"}},
    {"op": "add_atom", "atom_id": 8, "element": "O",
     "x": 237.32050807568876, "y": 110.0, "color": "#000000", "explicit_label": true},
    {"op": "add_bond", "a": 2, "b": 8, "order": 1,
     "style": "single", "color": "#000000"},
    {"op": "update_bond", "a": 2, "b": 8,
     "changes": {"order": 2, "style": "double"}}
  ]
}
```

![Before the patch: the O⁻–P⁺ pair, the note and the benzene ring](images/cli-apply-patch-before.png)

![After the patch: the ring carries a C=O](images/cli-apply-patch-after.png)

Supported operations: `add_atom`, `update_atom`, `move_atom`, `set_terminal_angle`, `add_bond`, `update_bond`, `remove_bond`, `add_note`, `move_note`, `update_note`.

Choose the bond order and display style together. For example, use
`hash_plain`, `wavy` or `dotted` with order 1. For order 2, use
`double_either` for unspecified stereochemistry or `dotted_double` and
`dotted_double_outer` for the two dashed placements. If an order change
would leave an incompatible style, supply both fields in the same operation.
Use `--dry-run` to check the proposed patch before writing a file.

When patching imported CDXML, `move_atom` also moves a charge symbol linked
to the atom by a native `represent` reference. Proximity alone does not link a
graphic to an atom. New notes carry their rotation in the native caption, and
leading blank lines are preserved in the text runs.

### Creating and editing notes

`inspect-document` returns `notes` (saved text, HTML, position and rotation),
`note_count` and `next_note_index`. Each `note_index` is the zero-based position
in that exact saved snapshot, not a persistent identity. Copy `source_sha256`
from inspection and inspect again after saving a changed document. The
`patch_contract` describes this requirement.

For a source with one existing note, use its `next_note_index` of `1`:

```json
{
  "format": "chemvas-graph-patch",
  "version": 1,
  "source_sha256": "<64 lowercase hexadecimal characters>",
  "operations": [
    {"op": "add_note", "note_index": 1,
     "note": {"x": 64, "y": 140, "text": "Condition",
              "style": {"font_size": 12, "color": "#245caa"}}},
    {"op": "move_note", "note_index": 0, "x": 80, "y": 108},
    {"op": "update_note", "note_index": 1,
     "content": {"style": {"font_size": 12}, "runs": [
       {"text": "TS", "style": {"font_weight": 700}},
       {"text": "2", "style": {"vertical_align": "sub"}}
     ]}}
  ]
}
```

- `add_note` appends at the current next index, including earlier additions in
  the same patch. Its `note` accepts the composition contract: `x`, `y`, either
  `text` or rich `runs`, optional `style`, and optional `rotation`.
- `move_note` changes only `x` and `y`; it preserves the exact saved text/HTML,
  rotation, note order and group references.
- `update_note` replaces the entire content and style with either `text` or
  `runs` and an optional base `style`. Omitted styles use composition defaults;
  they do not inherit the old formatting. Supply the full desired content when
  changing only a color or font. Position, rotation and group references remain.

Notes use the same validation and rich-text serializer as composition. No raw
HTML patch or implicit formatting merge is accepted. Inspect and patch reports
include note counts. As with graph operations, dry runs validate the complete
candidate and writes create a new file. Opening that file in the desktop uses
normal editable notes, Undo/Redo for subsequent edits, and native save/reopen;
the CLI does not insert an action into an already open window's history.

### Inspecting IDs for Patching

A `.cdxml` file is XML, not JSON; do not parse it with `json.loads`. Use
`inspect-document`, whose report carries the `source_sha256` of the exact input
bytes, the stable atom `id`s, and bonds located by their endpoint atoms `a` and
`b`:

```bash
chemvas inspect-document drawing.cdxml > inspection.json
python - <<'PY'
import json
from pathlib import Path
report = json.loads(Path("inspection.json").read_text(encoding="utf-8"))
print("source_sha256", report["source_sha256"])
for atom in report["atoms"]:
    print("atom", atom["id"], atom["element"], atom["x"], atom["y"])
for bond in report["bonds"]:
    print("bond", bond["a"], bond["b"], bond["order"], bond["style"])
PY
```

Inspection and composition spell the same atom differently. Do not copy one shape into the other:

```json
{
  "composition_atom": {"id": 1, "element": "NH3", "x": 92.0, "y": 72.0,
                       "explicit_label": true, "formal_charge": 1},
  "inspection_atom_excerpt": {"id": 1, "element": "NH3", "x": 92.0, "y": 72.0,
                              "color": "#000000", "explicit_label": true,
                              "annotation": {"formal_charge": 1},
                              "attached_mark_kinds": ["plus"]}
}
```

`composition_atom` is `compose-document` input: flat fields, where an omitted charge means 0. `inspection_atom_excerpt` is one entry of the `atoms` array in `inspect-document` output: charge and radical values are nested in `annotation`, and an omitted key means 0.

An uncharged, non-radical atom has `"annotation": {}` in inspection. Read `bond["order"]` for multiplicity, not `bond["style"]`: an order 2 bond may report style `single`.

Example operation to update an atom label:

```json
{"op":"update_atom", "atom_id":1, "changes":{"element":"O"}}
```

### Adjusting Terminal Angles

Adjust terminal substituent orientation programmatically:

```json
{"op":"set_terminal_angle", "pivot_id":6, "reference_id":2,
 "terminal_id":7, "angle_degrees":-120}
```

## Stored calculation plans

RDKit supplies 2D coordinates for the graph-only render path. Chemvas does not write `machine.json`.
A calculation plan already stored in a `.cdxml` file is kept when it still
matches the drawing. Save refuses when the current drawing would drop that plan.
There is no reaction-mapping panel and no command that creates or exports a plan.
Graph inspection is `inspect-document`.

### Paper size

Set the paper in the composition's `settings`; do not add a white rectangle to
simulate a larger page. The default remains A4 landscape. Available presets are
`A0`, `A1`, `A2`, `A3`, `A4`, `A5`, `Letter`, `Legal`, and `Tabloid`:

```json
{
  "settings": {"sheet_size": "A3", "sheet_orientation": "landscape"}
}
```

For exact width and height, use `Custom` and millimetres (10–3000 per side):

```json
{
  "settings": {
    "sheet_size": "Custom",
    "sheet_orientation": "landscape",
    "sheet_custom_size_mm": [600, 400]
  }
}
```

Custom dimensions are the actual width and height; orientation only changes
presets. Coordinates remain centered on `(0, 0)`, at 72 drawing units per inch.
For example, a 600 × 400 mm page spans approximately ±850.39 × ±566.93 units.
Leave space for labels and strokes, then run `check-layout --sheet-only`.
Changing paper dimensions does not translate or scale drawing objects. These
settings are retained by document editing and shared desktop/headless rendering.

### Assemble a reaction from molecule coordinates

`chemvas assemble-reaction input.cdxml --output assembled.cdxml` lays out a
single reaction step from participant and condition references. Supply local
molecular coordinates, existing plus signs and an arrow without global positions.
Render the resulting editable CDXML with `render-document`. See [ADR 0076](adr/0076-assemble-reaction-cli.md).

Add `--max-width-pt 468` to keep a fitting reaction unchanged or pack the components horizontally. The command checks the natural-size SVG export width before writing CDXML. Molecule coordinates within each fragment, font sizes, and bond lengths keep their original scale.

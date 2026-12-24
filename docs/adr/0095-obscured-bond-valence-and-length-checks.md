# ADR 0095: Check obscured bonds, valence and bond lengths

- Status: Accepted
- Date: 2026-12-24
- Extends: [ADR 0091](0091-visible-bond-checks.md)

## Problem

On 0.34.0, `check-layout` passed three kinds of drawings that are hard to read
or wrong:

- A label could hide its own bond. In a composed document with C(0, 0), an
  explicit `NH2` at (-17.32, -10) and C(0, 20), a wedge from C to `NH2` kept a
  stub of about 8% of its length. The stereochemistry could not be read, yet
  the report had no warnings. Layout QA compares atom labels only with
  nonincident bonds, and `invisible-bond` needs a bond with no ink at all. A
  right-hand `NH2` and an explicit `OH` showed the same effect to a lesser
  degree.
- A carbon whose bond orders summed to 7 passed. The editor already marks such
  atoms on the canvas with `overvalent_atom_ids()` in
  [`features.rendering.valence`](../../app/chemvas/features/rendering/valence.py).
- One 47-unit bond in a chain of 20-unit bonds passed.

## Decision

[Layout QA](../../app/chemvas/ui/export/layout_qa_service.py) adds three
warning codes. They run only in full mode, never with `--sheet-only`. Existing
codes, messages, limits, the report version and the exit codes stay as they
were. Each warning names atom IDs in `items`, has finite bounds and is sorted
with the existing deterministic order.

### `obscured-bond`

The renderer trims a bond at its endpoint labels before painting it. The check
therefore measures the painted bond path, not the label text. It maps the
bond's painted path into the frame of the axis between the two atoms, as
painted when the renderer turns a crowded branch, and takes
the extent of the ink along that axis. The visible fraction is that extent
divided by the bond length. The share hidden at each end is the distance from
the atom to the first ink, divided by the bond length. A bond is reported when
less than 30% of the axis carries ink and one endpoint with a visible label
hides at least 50% of the bond. Items list that label atom, then the bond.
Bonds without ink stay `invisible-bond`, so one bond never gets both codes.
Dotted bonds are exempt: their centered dots cover about 9% of the axis by
design ([ADR 0087](0087-centered-dotted-bonds.md)). The message says to omit
`explicit_label` or type `H2N` or `HO` for a hydride label, and otherwise to
lengthen the bond.

The table gives offscreen measurements at the default 20-unit bond. Each row
shows the visible fraction and the largest share hidden by one label:

| Case | Visible | One label hides | Result |
| --- | --- | --- | --- |
| Explicit `NH2` left: wedge, hash, plain, wavy, bold | 0.045–0.110 | 0.89–0.96 | reported |
| Explicit `NH2` right: wedge, hash | 0.197, 0.186 | 0.80, 0.81 | reported |
| Explicit `NH2` right: plain, wavy | 0.228, 0.225 | 0.77 | reported |
| Explicit `NHBoc` left (a centered group label) | 0.063–0.206 | 0.79–0.94 | reported |
| Explicit `OH` left, plain or wedge | 0.325 | 0.67 | silent |
| Explicit `OH` right | 0.399–0.411 | 0.59–0.60 | silent |
| `SO2Ph` left | 0.412–0.430 | 0.57–0.59 | silent |
| `OMe`, `MeO`, `HO`, `H2N`, `CF3`, `CO2H`, `N`, `O`, `OAc`, `OTBS`, `NMe2`, either side, plain or wedge | 0.622–0.674 | ≤ 0.38 | silent |
| `NH2`, `OH` without `explicit_label`, either side | 0.620–0.674 | ≤ 0.38 | silent |
| N–O, S=O, ¹³C=¹⁸O, N–N, N≡N, P–O, O⁻–P⁺, Si–O, Br–Br, ¹³C–C, D–C at 0°, 30° and 90° | 0.216–0.616 | ≤ 0.41 | silent |
| Explicit `NH2` left wedge at 25 and 30 units | 0.266, 0.388 | 0.73, 0.61 | reported, silent |

A single limit on the visible fraction cannot separate these cases. N≡N at 30°
keeps 0.216 of its axis, which is more than a right-hand `NH2` wedge at 0.197.
The second condition attributes the loss to one label instead. Its 0.50 limit
lies between 0.41, the most any single ordinary label hides here, and 0.77, the
least for a reported `NH2`. The 0.30 limit keeps a margin of 0.07 above the
reported right-hand `NH2` cases. An explicit left-hand `OH` at 0.325 is close
to it and may be reported where a platform's font is wider.

### `overvalent-atom`

The check calls `overvalent_atom_ids()` unchanged and reports each atom at its
coordinates. It adds no second valence table, so the policy's exemptions
remain. Aliases, radicals, metals, hypervalent elements and unlisted charge
states are not assessed, and neither are atoms bonded to an alias or metal or
by a dotted bond. An explicit label such as `NH2` is an alias to that policy,
so the carbon it is attached to is not assessed either. The coverage text says
so and still lists chemical correctness as unchecked.

### `uneven-bond-length`

`uneven_bond_lengths()` in
[`domain.document.graph`](../../app/chemvas/domain/document/graph.py) is
Qt-free. Ordinary bonds are non-dotted bonds of positive length. Each
structure, connected by ordinary bonds, is compared with the median length of
its own ordinary bonds, so two molecules drawn at different scales are never
compared with each other. A structure needs at least 5 ordinary bonds. Only
acyclic bonds and bonds of an isolated ring of up to eight atoms are judged.
One iterative bridge search and a union-find pass classify the bonds. A bond
shorter than 0.4 or longer than 2.0 times the median is reported. Structures
containing atoms with stored perspective coordinates are skipped, because a 3D
rotation shortens bonds on purpose.

Length ratios to the structure median, measured for this decision:

| Source | Ratio range |
| --- | --- |
| `examples/*.cdxml`, `examples/release-validation/*.cdxml`, `tests/fixtures/**/*.cdxml` | 1.000 in every structure with two or more bonds |
| The 31 named structure templates | 1.000 |
| Ring templates `chair`, `chair_flip`, `benzene`, regular 3–12 | 1.000 |
| Ring template `boat` | 0.593–1.440 |
| Requested problem: one 47-unit bond among 20-unit bonds | 2.35 |

The graph-only render path lays out molecules with RDKit
(`Compute2DCoords(forceRDKit=True)`). The same call gives whole-structure
ranges of 0.53 for bicyclo[2.2.2]octane, 2.19 for adamantane, 3.00 for cubane,
2.39 for strychnine, 2.49 for twistane, 0.53–1.47 for morphine, 0.73–1.01 for
paclitaxel, 1.51 for
[2.2]paracyclophane, 0.38–1.94 for β-cyclodextrin and 0.45–1.90 for
cyclobis(paraquat-p-phenylene). These come from the bonds of fused, bridged
and large rings. Counting only judged bonds, every one of these molecules
stays within 0.73–1.47. The exception is cucurbit[7]uril, whose layout places
carbonyl oxygens 5.6–12.2 median lengths away; those bonds are reported. The
same morphine layout draws a ring bond to nitrogen at 0.53 times the median.
Its label leaves 26% of that bond visible, so it is reported as
`obscured-bond`, beside an existing `bond-bond-overlap`.

The limits keep a margin on both sides. 2.0 lies above the boat's 1.44 and the
judged RDKit bonds' 1.47, and below the requested 2.35. 0.4 lies below the
boat's 0.59 and the judged RDKit bonds' 0.73, so short bonds to hydrogen or
perspective substituents are tolerated. Judging every ring bond, or comparing
with a document-wide median, would have reported the bridged layouts or the
second of two consistently drawn molecules.

### Consumers

`examples/publication_preflight.py` gives guidance for the three codes.
`examples/repair_figure.py` defines the drawing codes that rigid moves cannot
change: `obscured-bond`, `overvalent-atom`, `uneven-bond-length`,
`hidden-carbon`, `invisible-bond` and `zero-length-bond`. They never point at a
note, so a figure repair ends as `review` with stop reason `unsupported`.
`repair_scheme.py` and `repair_route.py` stop before the first round with
`unsupported_reason`. `repair_route.py` now reports `review` for every stop
other than a pass, instead of only for an exhausted search.

## Verification and limits

[Service tests](../../tests/test_layout_qa_service.py) cover each code's
positive cases, both endpoint orders, item and bounds shape, sheet-only
silence and the silent cases in the tables, including dotted and fully clipped
bonds. They also cover the valence exemptions, bridged and macrocyclic rings,
the boat, two scales, too few bonds and perspective. [CLI
tests](../../tests/test_document_layout_check_cli.py) check the three codes in
one document, the updated coverage text and a corpus of `examples/*.cdxml`,
`examples/release-validation/*.cdxml` and `tests/fixtures/**/*.cdxml`. The
corpus documents stay without these warnings, and the example documents stay
clean. Example tests check the `review` outcome and the guidance.

The work is linear in bonds and atoms, apart from sorting. The obscured-bond
check uses one transform and one bounding box per painted bond, so the
existing layout limits are unchanged.

The label measurements come from offscreen Qt on macOS. Other platforms'
fonts can move a measurement by a few hundredths, and the margins above allow
for that. The checks do not decide whether a label is attached at the intended
atom or whether a drawing is chemically correct. They do not judge bond
lengths in fused, bridged, spiro or larger rings, in structures with fewer
than five ordinary bonds or in perspective projections. A deliberately long
acyclic bond, such as a schematic linker, is reported and needs review.

# Examples

[한국어](README.ko.md)

Sample schemes, starter documents, and reproducible publication recipes.

## Publication Preflight

From the repository root, use the Python environment where Chemvas is installed. To check several drawings, list their CDXML paths before `--output-dir`.

```sh
python examples/publication_preflight.py examples/first-scheme.cdxml --output-dir preflight-out --width-mm 84 --min-font-pt 6 --max-height-mm 120
```

The default width is 84 mm and the minimum font size is 6 pt. Height is limited only when you set `--max-height-mm`. Use positive finite values and adjust them to your journal’s requirements.

Open the numbered SVGs and `report.json` in the new output directory. The same JSON goes to stdout. Check each figure’s `issues` for affected objects and bounds, the smallest text and its size, or excess height.

| Status | Meaning |
| --- | --- |
| `pass` | No issues detected within the checks. The batch exits with `0` when all pass. |
| `review` | Inspect overlaps, objects outside the sheet, drawing warnings such as obscured bonds, overvalent atoms or uneven bond lengths, small type or excess height. The batch exits with `1` unless an error occurred. |
| `error` | The checker continues with the next drawing after a failure. Any error or invalid invocation gives exit code `2`. |

Each figure reports the physical dimensions in its SVG. These can differ slightly from the requested width because of rounding. Treat suggested widths as estimates and rerun the check after resizing. Use only SVGs listed in the report. A failed check may leave an unverified file.

`minimum_font_pt` is `null` when no text is measurable. Review chemistry, appearance and text within images separately.

## Layout Repair

From the repository root, run the script on one CDXML file with a new output folder. By default, it tries conservative nearby note moves for existing layout overlaps without changing your source file or chemical structure.

```sh
python examples/repair_figure.py drawing.cdxml --output-dir repair-out
```

Optional flags are `--max-rounds` (default `4`), `--width-mm` (`84`), `--min-font-pt` (`6`), `--max-height-mm`, and `--proposer`. The same fixed checks apply to the initial drawing and every candidate. Only verified improvements that strictly reduce issues (comparing code and items, ignoring bounds) without adding new ones are saved to `repair-out/revised.cdxml`. The run stops on pass, round limit, or unsupported issues, and writes `report.json` (also printed to stdout) with `status`, `structure_verified`, `history`, `initial`, and `final`.

| Status | Exit | Meaning |
| --- | --- | --- |
| `pass` | `0` | No layout issues remain under the fixed checks. Use `revised.cdxml` if created, and review chemistry and appearance separately. |
| `review` | `1` | Issues remain, rounds ran out, or an issue is unsupported. Manual layout review is needed. Use `revised.cdxml` only if present with `structure_verified: true`. |
| `error` | `2` | Invalid arguments, existing output folder, or failed check or verification. Fails closed with no `revised.cdxml`. |

The script checks both the saved editing state and native CDXML for changes beyond the requested note positions. Check that moved labels still identify the right structures. The executable receives the structure and note contents.

With `--proposer`, supply a trusted local executable run directly with no shell and a timeout. The script itself needs no external service. Each round passes one JSON object on stdin containing `round`, `inspection`, `figure`, `history` (prior outcomes, including rejected issues), `settings`, and `allowed_note_indices`.
It must print one `chemvas-graph-patch` JSON object on stdout bound to the current `source_sha256`, using only finite-coordinate `move_note` operations for `allowed_note_indices`. Copy the digest from `inspection.source_sha256`.

`{"format":"chemvas-graph-patch","version":1,"source_sha256":"<sha256>","operations":[{"op":"move_note","note_index":0,"x":120,"y":80}]}`

## Reaction Scheme Standardization

Run `examples/repair_scheme.py` from the repository root with a new output directory on simple Chemvas-snapshot schemes. Supported schemes have one straight horizontal rightward arrow (attached conditions above or below move with the arrow), two molecular components on opposite sides, and no free notes or extra drawings.

```sh
python examples/repair_scheme.py examples/first-scheme.cdxml --output-dir scheme-out --width-mm 60 --min-font-pt 6
```

Optional flags are `--width-mm` (`84`), `--min-font-pt` (`6`), `--max-height-mm`, `--gap` (`12`), `--min-gap` (`4`), `--max-gap` (`24` or `--gap`, whichever is larger), `--max-rounds` (`4`), and `--proposer`. Gaps use drawing units, font sizes are never edited, and the fixed width, font, and height limits are never relaxed. Each trial starts from the unchanged source, calls `layout-document` to center the arrow with attached conditions, balance gaps, align the structures, and pack spacing for the actual font size, then checks structure invariants and verifies against the original thresholds. Default search tries the requested gap, narrows toward `--min-gap` when text is too small, and widens toward `--max-gap` when too tall.

The run exits `0` (`pass`), `1` (`review`), or `2` (`error`), prints JSON to stdout, and writes `report.json` with `status`, `structure_verified`, `initial`, `final`, and `history`. It saves `revised.cdxml` in the new output directory only for a passing, verified result and never overwrites the source.

With `--proposer`, supply a trusted local executable run directly without a shell and with a timeout. Each round sends JSON with `round`, `inspection`, `figure`, `scheme`, `history`, `settings`, and `source_sha256` on stdin, and accepts only `{"source_sha256":"<sha256>","gap":8}` on stdout with a finite gap inside the configured bounds and the current source hash, rejecting stale or invalid output.

Unsupported arrows, extra components, free notes, shapes, orbitals, brackets, or files without a Chemvas snapshot stop as `review`. Drawing warnings inside a structure, such as `obscured-bond`, `overvalent-atom`, `uneven-bond-length` or `hidden-carbon`, also stop as `review` with `unsupported_reason`, because spacing cannot change them. Treat `--proposer` as trusted code because it receives the inspection, figure data, and structure, and review chemistry, conditions, and appearance manually.

## Multi-step Schemes and Independent Rows

Add `--layout PLAN.json` to the same command for A → B → C or multiple independent rows. Omit it to keep the existing single-row behavior.

```sh
python examples/multistep_example.py --output-dir demo
python examples/repair_scheme.py demo/source.cdxml --layout demo/layout.json --output-dir checked --width-mm 160 --min-font-pt 6
```

Use only trusted, user-authored rows. Copy atom IDs from `inspect-document`, use saved arrow indices in reaction order, and set `source_sha256` to the SHA-256 of the exact native CDXML bytes. No extra fields are allowed.

`{"format":"chemvas-scheme-layout","version":1,"source_sha256":"<sha256>","rows":[{"blocks":[{"atoms":[0,1]},{"atoms":[2,3]},{"atoms":[4,5]}],"arrows":[0,1]}]}`

Each row needs at least two blocks, each containing one complete connected component, and exactly one arrow per transition. Use every atom and arrow exactly once across all rows. Only plain horizontal right-pointing single arrows with attached labels are supported. A Chemvas snapshot is required. Free notes, shapes, orbitals and brackets remain unsupported.

Each trial passes `rows` unchanged to `layout-document`, preserves arrow order and aligns rows with the same column count. It never guesses chemistry. The same `verify_scheme` checks and fixed width, height and font limits apply.
Only `--layout` adds row spacing controls. Set `--row-gap` (default `30`) and `--min-row-gap` (default `6`) in positive drawing units. The `--proposer` stdout JSON `{"source_sha256":"<sha256>","gap":8}` may also include `"row_gap":24` in this mode. Proposals can adjust spacing only.

## Branching and Converging Routes

Use `repair_route.py` for forks, joins, continuing chains and independent rows. It lays out the route you specify and never predicts a synthesis. Choose new output directories.

```sh
python examples/branching_example.py --output-dir demo-route
python examples/repair_route.py demo-route/source.cdxml --layout demo-route/route.json --output-dir checked-route --width-mm 160 --min-font-pt 6
```

The generated `route.json` uses `chemvas-route-layout` version 1. Set `source_sha256` to the SHA-256 of the exact source CDXML bytes. All indices start at zero.
In `blocks`, bind each complete connected component once by its `atoms` to a distinct `column`, `row` cell. Columns must be consecutive from zero. Nonnegative rows may have gaps.
In `edges`, bind each saved `arrow` once to `from` and `to` block indices. Reuse the same block index for a shared structure.
Each straight rightward arrow must lead to the next column. It must be horizontal within a row, slope down toward a larger row number or slope up toward a smaller one.

In `notes`, assign each free `note` once. Set `block` or `arrow` with `side` set to `above` or `below`, or give absolute `x` and `y` in saved drawing coordinates. Notes on the same side of an anchor stack.
Use single, unlabelled Chemvas arrows. Place conditions as free notes. The editable intermediate `revised.cdxml` retains arrow vectors, chemistry and rich text by translation. For publication, open `publication.svg` or the native interchange file `publication.cdxml`. These use shared stems, tangent quarter circles and solid terminal heads. Each branch can peel off once in each vertical direction. The native projection retains the existing molecular representation (which can include embedded images) and has no Chemvas snapshot. Keep the source for further edits. Both layouts must pass preflight.
A native Chemvas snapshot is required. Extra marks, shapes, orbitals, brackets, perspective and calculation plans are unsupported. Drawing warnings inside a structure stop as `review` before any round.

Each round checks invariants before preflight. Use the feedback to adjust spacing within fixed width, minimum font and optional `--max-height-mm` limits. Defaults are `--gap 16 --row-gap 24 --max-rounds 4`.
Use only a trusted executable for `--proposer`. It receives round feedback on stdin and must return only JSON such as `{"source_sha256":"<sha256>","gap":16,"row_gap":24}` on stdout.

## Publication Figure Gallery

All sample PNG figures are exported at 600 DPI.

### Molecule pair
Two anisole structures with baseline-aligned captions and subscript/superscript identifiers. [Download PNG](publication-pair.png).

![Two anisole drawings with aligned captions](publication-pair.png)

### Independent molecular parts
Two independently aligned molecular parts sharing a single caption block. [Download PNG](publication-independent-parts.png).

![Independently aligned molecular parts with a shared caption](publication-independent-parts.png)

### Two-row comparison
Two multi-step reaction rows with uniform column widths and labeled arrows. [Download PNG](publication-comparison.png).

![Two symbolic input-output rows with aligned columns](publication-comparison.png)

To regenerate or modify these figures, see [Publication Figure Recipes](../docs/PUBLICATION_SCHEMES.md).

## Getting Started

Open [first-scheme.cdxml](first-scheme.cdxml) via **File ▸ Open** for an editable reaction scheme.
[Walkthrough](../docs/FIRST_SCHEME.md) · [한국어](../docs/FIRST_SCHEME.ko.md) · [SVG](first-scheme.svg) · [PNG](first-scheme.png).

- Opening, editing, and figure export work with `pip install chemvas`.

## Release validation documents

The [five public CDXML cases](release-validation/README.md) cover saving, reopening,
notation, grouping, images and native XML. Use the same copies on every release target.

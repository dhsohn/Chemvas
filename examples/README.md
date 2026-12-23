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
| `review` | Inspect overlaps, objects outside the sheet, small type or excess height. The batch exits with `1` unless an error occurred. |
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

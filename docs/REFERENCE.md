# Chemvas reference

[한국어](REFERENCE.ko.md)

Detailed reference guide for Chemvas covering application startup, drawing tools, document formats, figure export, and keyboard shortcuts. For a quick start, see the [README](../README.md); for headless automation, see the [Agent CLI guide](AGENT_CLI.md).

## Running

```bash
python app/main.py    # development tree
chemvas               # after install
chemvas --help        # root CLI help without starting Qt
chemvas --version     # package version without starting Qt
```

- **Drawing**: Select a tool from the toolbar and click/drag on the canvas.
- **Templates**: Click the canvas to place a ring. Use Insert ▸ Structure Template for a complete molecule.
- **Sample Files**: Open pre-built examples via **File ▸ Open** from [`examples/`](../examples/) (see [examples README](../examples/README.md)).
- **New Canvas (`Ctrl+N`)**: Opens a fresh canvas inheriting page size, orientation, bond length, and styling from the active document.

## Drawing features

![Draw a structure: drag bonds, press 2 on a bond, type o on an atom, fuse a ring](images/walkthrough-drawing.gif)

![Arrows and labels: draw arrows, double-click to label, draw a reaction profile with snapping lines](images/walkthrough-arrows.gif)

![Select, move, rotate, align: move, rotate knob, flip, align middle, distribute](images/walkthrough-editing.gif)

- **Bonds**
  - **Types**: Single, Double, Triple, Bold, Wedge, Hash, Dotted, and Wavy.
  - **Bold editing**: Clicking a bond or dragging along it preserves its order and double-bond alignment. Crossed unspecified double bonds cannot be changed with Bold.
  - **Snapping**: 30° angle snapping with standardized default bond lengths.
  - **Shortcuts**: Hover over a bond and press `1` (single), `2` (double), `3` (triple), `w` (wedge), `h` (hash), or `d` (dotted).
  - **Length Adjustment**: Changing bond length rescales the molecular framework, ring fills, and bound marks proportionally around the molecule center.
  - **Wavy bond**: Choose **Wavy** ("Wavy bond (unknown stereochemistry)") among the Bond tool's style buttons, then drag to draw one or click an existing bond to convert it. A wavy bond is always a single bond; clicking one that is already wavy changes nothing. It has no keyboard shortcut, and it is separate from the Line tool's wavy line. Wavy bonds are saved as native CDXML wavy bonds. MOL interchange does not support them.
  - **Chain**: With the plain **Single** bond selected, hold `Shift` and drag to draw a zig-zag chain of standard bonds with 120° angles. The drag direction snaps like a single bond, and a live count shows the number of bonds (1–50, set by how far you drag along that direction). Starting from a terminal atom continues the zig-zag from its neighbor. The last drag preview you see decides the result, a chain or a regular bond. Pressing or releasing `Shift` without moving the mouse again before you release the button does not change it, so move the mouse to refresh the preview. Other bond styles, including Double and Triple, do not draw chains.

- **Rings & templates**
  - **Quick Insertion**: Benzene, cycloalkanes (3- to 8-membered), and chair conformations.
  - **Ring Fusion**: Drag from an existing bond or press `a` (benzene), `4`–`8` (4- to 8-membered regular ring), `9` (chair), or `0` (mirrored chair) over a bond to fuse a ring.
  - **Ring Fill**: Select a completed ring cycle and open the Ring Fill palette to apply colored fills.
  - **Structure template library**: **Insert ▸ Structure Template…** opens a list of named molecules grouped by category, each with its formula. Search the list to narrow it, and select a template to see a preview. Click **OK** (or double-click it) to insert it at the center of the view, scaled to the document bond length. It is inserted like a paste: one Undo step, the result is selected, and the Select tool becomes active so you can drag it into place. Inserting the same template again offsets the copy instead of stacking it. Templates are neutral, complete molecules drawn as plain atoms with explicit single and double bonds (aromatic rings in one Kekulé form) and no attachment points. Secondary ring nitrogens show N–H explicitly. Other hydrogens are implicit.
    - **Aromatic heterocycles**: Pyridine, Pyrimidine, Pyrazine, Pyrrole, Furan, Thiophene, Imidazole, Oxazole, Thiazole.
    - **Saturated heterocycles**: Piperidine, Piperazine, Morpholine, Tetrahydropyran, 1,4-Dioxane, Pyrrolidine, Tetrahydrofuran (THF).
    - **Ligands**: Triphenylphosphine (PPh3), Tricyclohexylphosphine (PCy3), 2,2'-Bipyridine (bpy), TMEDA.
    - **Protecting group reagents**: Boc2O, CbzCl, Ac2O, BzCl, BnBr, PMBCl, MOMCl, DHP, TMSCl, TBSCl, TsCl.

- **Arrows**
  - **Styles**: Reaction arrows, equilibrium (balanced or biased), resonance, curved, dashed, and circular arc arrows (90°, 180°, 270°; hold `Shift` to invert arc direction).
  - **Settings**: Arrow width and arrowhead size are configurable across the document with real-time preview and full Undo/Redo. The **Default**, **Bold** and **Fine** presets set both at once.
  - **Endpoint Snapping**: Arrow and line endpoints snap to nearby endpoints within 12 pixels.

- **Arrow labels**
  - The shared toolbar applies to the last focused label field. Select text and choose **x₂** (subscript) or **x²** (superscript) to apply formatting directly in the input. Click the same button again to return to normal text. **H₂O** subscripts the numbers of all formulas in the selection, or in the whole field without one. Names such as TS1 and charges such as Fe3+ stay. **Symbols** inserts Δ, °, ±, ‡ and reaction arrows at the cursor.
  - **Editing**: Double-click an arrow or line to edit conditions above and below.
  - **Formatting**: Existing labels appear with their subscript/superscript formatting. Use the buttons instead of typing markup.
  - **Multiline**: Supports multiline text with formatting visible directly in the input. Labels automatically inherit document font settings and move with the arrow.

- **Lines**
  - Draw non-bond lines (solid, dashed, wavy, bold) for energy-level profiles or connectors.
  - Hold `Shift` while dragging to constrain angles to 15° increments. Clicking without dragging places a standard horizontal level.

- **Brackets & annotations**
  - Square, round, and curly brackets, plus dagger (`†`) and double dagger (`‡`) markers.
  - Select and drag bracket strokes to reposition them.

- **Orbitals**
  - Supports s, p, sp, sp2, sp3, d, and MO bonding/antibonding representations.
  - Click an orbital to show its scale and rotation handles. Toggle orbital shading via Phase On/Off.

- **Notes (Text)**
  - Rich-text notes with customizable font family, size (6–96 pt), weight, color, alignment, and sub/superscripts. The **H₂** button subscripts the numbers of all formulas in the note or in the selected text.
  - **Note Appearance**: Configure background fill, border color, opacity, padding, and line spacing globally via **Edit ▸ Note Appearance…**. The fill and border buttons show a swatch beside each color code.

- **Atom labels**
  - Supported aliases: `Me`, `Et`, `OH`, `NH2`, `SH`, `Ph`, `PPh3`, `OMe`, `Boc`, `CO2Me`, `t-Bu`, `tBu`, `i-Pr`, `CF3`, `OTs`, `Ts`, `OMs`, `Ms`, `OTf`, `Tf`, `Ns`, `OAc`, `Ac`.
  - An abbreviation stays the label that was drawn. Chemvas does not expand it into atoms.

- **Charge marks**
  - Hover over an atom and press `+` or `-` to increment/decrement formal charge.
  - Bound marks can be dragged or nudged for optimal visual clarity while remaining chemically bound to their parent atom.
  - Right-click a mark and choose **Reassign to atom…** to reassign it to another atom.
  - Charge and radical marks maintain independent color settings from their parent atoms.

- **Coloring**
  - Select a color swatch before painting. Atoms, bonds, notes, and charge marks can each be colored independently.

- **Grid & snapping**
  - Cycle through **None → Hex → Square** via the status bar.
  - Grid spacing is calibrated to half a standard bond length. Arrow endpoints snap intelligently to existing endpoints and grid points.

- **Page view**
  - A new window and a newly opened document show the whole page, at no more than 100%. The page keeps fitting as you resize the window or change the sheet setup, until you choose another zoom; **Fit** or **View ▸ Fit to Window** (`F6`) turns this on again.
  - An empty page shows a short hint on how to begin. It disappears with the first object and is never exported.

- **Visual feedback**
  - **Angle & Length Guides**: Interactive badges display bond angles and lengths while sketching.
  - **Valence Checking**: Toggle **View ▸ Valence Checking** to highlight questionable valences for common main-group elements (H, B, C, N, O, F).

- **Editing & transformation**
  - **Selection feedback**: While something is selected, the status bar counts layout objects by kind. A molecule or group counts as one; partial molecular selections follow the same units as alignment. Align requires at least two objects, and Distribute at least three. Disabled controls explain the required count.
  - **Selection**: Click individual atoms/bonds or drag a marquee box. Group/ungroup elements using `Ctrl+G` / `Ctrl+Shift+G`.
  - **Right-click menu**: Right-click an object for the commands that apply to it, such as Cut, Copy, Delete, Flip and Arrow Labels. Right-click inside a selection to act on all of it. Group, Align and Distribute appear when enough objects are selected.
  - **Paste Here**: Right-click a blank spot on the sheet to center the copy there. Near an edge, Chemvas shifts the copy inward to keep it on the sheet when possible. The same menu offers Select All. Edit ▸ Paste and `Ctrl+V` (`Cmd+V` on macOS) keep their usual placement.
  - **Lasso**: With the Select tool, hold `Alt` (`Option` on macOS) and drag from empty canvas to draw a freehand loop. Releasing selects the objects inside the loop, not everything in its bounding box; touching one member of a group selects the whole group. The loop replaces the current selection; add `Shift` or `Ctrl`/`Cmd` to add to it instead. A plain drag still draws the rectangular marquee, and `Alt`+press on an object selects it as usual. Switching tools mid-drag cancels the lasso and leaves the selection unchanged.
  - **Delete**: Press `Backspace` or `Delete` to remove the selection. With nothing selected, point to an atom or bond and press either key. On a labeled atom with a bond, the first press clears the label. Removing the last bond from an unlabeled carbon also removes the residual atom.
  - **Transformation**: Flip horizontally (`Ctrl+Shift+H`), flip vertically (`Ctrl+Shift+V`), or rotate (`Alt+Up/Down` for 15°, `Alt+Left/Right` for 1°).
  - **Alignment**: Align structures (left, center, right, top, middle, bottom) and distribute them evenly via the **Edit** menu.

## The `.cdxml` file format

Chemvas saves working documents as CDXML. Supported structures and graphics use
native CDXML objects; a verified snapshot preserves full Chemvas editing state.
Drawing styles without a native mapping also carry a PNG visual projection.

Wavy bonds are saved as native CDXML wavy bonds.

Existing `.chemvas` files are unsupported. Internal JSON schema versions belong
to undo, clipboard, recovery and embedded editing state, not a separate working
file format. See [document compatibility](DOCUMENT_COMPATIBILITY.md) for the
limits of editing the same file in another application.

## Multipage CDXML

File ▸ Open and the document reader accept one page per file. A CDXML file with
several pages is not opened as one document, and Chemvas has no multipage
editing session or tabs for the pages of one file. Instead, one page at a time
is extracted into an ordinary single-page file, edited there, and put back into
a **new** multipage file. The multipage source is only read.

Keep the extracted file’s `ChemvasPageSource` attribute. It records the original file digest and page number. If the source changes or another editor strips this attribute, extract the page again before editing.

### In the app

Only the selected page is rendered. If its standalone CDXML exceeds 512 KiB or
cannot be rendered, you can still select it by number. The preview may omit
decorative elements and never changes the source.

- **File ▸ Multipage CDXML ▸ Extract Page and Edit…** Choose the multipage
  file, the page, and a new file name (suggested: `<name> - page N.cdxml`). The
  dialog previews the selected page. The page is saved as a standalone single-page file that carries the
  document's shared settings, fonts and colors, then opened. File ▸ Open on a
  multipage file offers the same extraction.
- Edit and save that file as usual.
- **File ▸ Multipage CDXML ▸ Replace Page from Edited File…** Choose the
  multipage file, the page to replace, the edited single-page file, and a new
  file name (suggested: `<name> (edited).cdxml`). The result is written to the
  new file. Neither input is changed and an existing file is never overwritten.
  The dialog previews the selected page in the original document. After saving,
  choose **Show in Folder** to open the folder containing the new file.

### From the command line

`examples/cdxml_pages.py` does the same without the window. It needs the
`chemvas` package to be importable (installed, or `PYTHONPATH=app` in a checkout).

```bash
digest=$(python examples/cdxml_pages.py list figures.cdxml | python -c 'import json,sys; print(json.load(sys.stdin)["source_sha256"])')
python examples/cdxml_pages.py extract figures.cdxml --page 2 --output page2.cdxml
# edit page2.cdxml in Chemvas and save it
python examples/cdxml_pages.py replace figures.cdxml --page 2 \
  --edited page2.cdxml --source-sha256 "$digest" \
  --output figures-edited.cdxml
```

Pages are numbered from 1. `list` prints the page count and a SHA-256 for the
file and each page. `replace` requires the digest of the multipage file you
extracted from, and refuses a stale one. Each command prints a JSON report on
stdout and exits 0, or exits 2 on an error and writes nothing. Output paths must
not exist.

### Limits

- Replacement is refused, leaving the document unchanged, when the edited file
  is not a single-page native document, has a different page ID than the chosen
  page, or changed document settings, shared objects, or existing fonts and
  colors. Fonts and colors the edit appended are merged.
- Pages must not reference each other's objects. IDs the edit added that collide
  with another page are renumbered only where every reference to them is
  understood; otherwise the replacement is refused.
- Entity declarations and internal DTDs, non-UTF-8 text, a page nested inside
  another object, more than 1000 pages and very deep nesting are refused, as is
  a source or result over the document byte limit. Shared resources are copied
  into every extracted page, and the split is refused if that would exceed twice
  the limit.
- Chemvas snapshot comments are not carried into extracted pages or the merged
  file, and the merged file is re-serialized, so formatting is not preserved
  byte for byte. Other pages keep their content.
- Pages cannot be added, removed or reordered, and the source cannot be updated
  in place.
- Single-page behavior is unchanged: a multipage file is still refused by the
  single-page reader, and binary CDX is still unsupported. The merged file has
  been checked with Chemvas's own reader only, not in ChemDraw.

See [ADR 0093](adr/0093-multipage-cdxml.md).

## Autosave & recovery

- **Continuous Snapshots**: Automatically saves snapshots to the user application data directory every few seconds without touching your working files.
- **Documents Autosave Skips**: If the snapshot of a document with unsaved changes would adjust or omit data, such as a Calculation Plan whose atoms no longer match an edited structure, autosave skips that document and keeps saving the others. Recovery keeps the document's last autosaved copy, if it has one; edits made since are not recoverable until the problem is resolved. The status bar names the document and the reason until a later autosave saves it. Quit still asks whether to save or discard its unsaved changes.
- **Crash Recovery**: Choose **File ▸ Recover Unsaved Work…** to open interrupted work as new unsaved copies. Startup does not automatically reopen documents. Recovery files remain until an autosave has saved the copies without skipping any document; unreadable recovery files are retained with a warning.
- **Save or Discard**: Save recovered copies to keep them. Work explicitly discarded during a completed clean exit is removed from recovery.
- **Cleanup Failures**: If the recovery files cannot be removed once their copies are autosaved, autosave and Quit continue and the status bar shows **Recovery cleanup paused**. Each later autosave retries the removal; recovery files still left when Chemvas quits are offered again by the next recovery.
- **Session Safety**: Unsaved tabs display a `●` indicator. The File menu maintains an **Open Recent** list for rapid access.

## Figure export

The export dialog previews the chosen scope and background and shows the final
physical dimensions (plus pixels for raster output). SVG and PDF dimensions
include whole-point rounding. The preview is fitted to the panel, not actual size.
Width, height and minimum-font controls are always visible. Empty selections
and invalid dimensions disable Export; minimum-font checks run when exporting.
CDXML working documents use Save or Save As rather than Figure Export.

Export publication-grade figures in plain SVG, PDF, PNG, or TIFF formats:

- **Vector Outlines**: Atom and arrow labels are rendered as vector glyph outlines in SVG and PDF, ensuring perfect typography across all platforms without requiring local font installations.
- **Physical Column Presets**: Match standard publication column widths (e.g., 84 mm for 1-column, 174 mm for 2-column) at explicit target DPIs (up to 1200 DPI).
- **Lossless TIFF**: Exports with lossless LZW compression and full transparency support.

## Chemistry I/O

### MOL interchange

- **File ▸ Open** reads a 2D MDL Molfile (`.mol`, V2000) as a new drawing. **File ▸ Export MOL…** writes the selected atoms and both ends of each selected bond. As with Copy, it includes every bond between those atoms. Use Select All to export the whole drawing.
- The canvas and exported figures can show branches outside a ring and rotate terminal bonds to separate labels. Each branch moves as a unit. Protected stereobonds, blocked placements and moves that would change the E/Z geometry of a double bond prevent adjustment. MOL export keeps the underlying coordinates.
- Ordinary double bonds to heteroatoms such as C=O and C=N are centered by default when the bond itself is outside a ring.
- Charges, radicals, and `double_either` flags in that V2000 subset are kept. 3D coordinates, isotopes, aromatic bond type 4, and V3000 are refused.
- Wavy bonds are not supported in MOL interchange.
- A drawn abbreviation such as `Ph` or `CF3` is not an MDL element. Export stops instead of inventing the group's atoms. There is no SMILES field, Molecule Info inspector, 3D preview, or XYZ export.

## Keyboard shortcuts

**Help ▸ Keyboard Shortcuts** lists the tool, atom, bond, selection and note shortcuts in the app. The list can stay open while you draw. Select tools from the canvas or edit hovered atoms/bonds with the shortcuts below. Move the pointer over blank canvas to use a tool shortcut without editing an atom or bond.

While editing a note, press `Ctrl+B` for bold or `Ctrl+I` for italics (`⌘B` and `⌘I` on macOS). With no text selected, the style applies to what you type next.

- **Canvas & Tools**: Select `Space`, Bond `X`, Atom `A`, Text `T`, Arrow `E`, Benzene `J`, Brackets `Shift+T`, Orbitals `Shift+G`, Charge/Radical `Shift+E`, Perspective `Alt+D`
- **Atom Editing (hover over atom)**: Change element via [Atom-label hotkey map](#atom-label-hotkey-map), charge `+`/`-`, edit label `Enter`, sprout bonds/groups/rings via [Atom structure-sprouting hotkeys](#atom-structure-sprouting-hotkeys) (`0`–`9`, `a`, `u`, `v`, `z`)
- **Bond Editing (hover over bond)**: Single `1`, Double `2`, Triple `3`, Bold `b`, Wedge `w`, Hash `h`, Dotted `d`, Bold double `Shift+B`, Dotted double `Shift+D`, double-bond alignment `l`/`c`/`r`, Benzene fusion `a`, Ring fusion `4`–`8`, Chair fusion `9`, Mirrored chair fusion `0`
- **Transformations**: Flip Horizontal `Ctrl+Shift+H`, Flip Vertical `Ctrl+Shift+V`, Rotate `Alt+Up/Down` (15°) / `Alt+Left/Right` (1°), Nudge `Shift+Arrows` (10 pt)
- **Alignment**: **Edit ▸ Align** (Left, Center, Right, Top, Middle, Bottom) and **Edit ▸ Distribute** (Horizontally, Vertically)
- **General**: Save `Ctrl+S`, Open `Ctrl+O`, Select All `Ctrl+A`, Group `Ctrl+G`, Ungroup `Ctrl+Shift+G`, Undo `Ctrl+Z`, Redo (use shortcut displayed by Edit ▸ Redo, e.g. `Ctrl+Shift+Z` on Linux), Delete selection or hover `Backspace`/`Delete`
- **View**: Actual Size `Ctrl+0` or `F5`, Fit to Window `F6`, Zoom In `Ctrl++` or `F7`, Zoom Out `Ctrl+-` or `F8`

### Atom-label hotkey map

Hover over an atom and press a key to quickly replace its element or group:

| Key | Label | With Shift → label |
| --- | --- | --- |
| `a` | — (sprout benzene) | `Ac` |
| `b` | `Br` | `B` |
| `c` | `C` | `Cl` |
| `d` | `D` | — |
| `e` | `Et` | `CO2Me` |
| `f` | `F` | `CF3` |
| `h` | `H` | `Cbz` |
| `i` | `I` | — |
| `k` | `SO2` | `t-Bu` |
| `l` | `Cl` | `Li` |
| `m` | `Me` | `MgBr` |
| `n` | `N` | `NO2` |
| `o` | `O` | `OMe` |
| `p` | `P` | `Ph` |
| `q` | `O` | `Fmoc` |
| `r` | `R` | — |
| `s` | `S` | `Si` |
| `w` | `N` | — |
| `x` | `X` | — |
| `y` | — | `Boc` |
| `z` | — (sprout triple bond) | `N3` |

### Atom structure-sprouting hotkeys

Hover over an atom and press a key to sprout a bond, group, or ring from that atom:

| Key | Action |
| --- | --- |
| `0` | Sprout a single bond with direction snapped to 60-degree steps |
| `1` | Sprout a single bond using default growth direction |
| `2` | Sprout an acetyl group |
| `3`, `a` | Sprout an attached benzene ring |
| `4` | Sprout a wedge bond |
| `5` | Sprout a hashed bond |
| `8` | Sprout a double bond |
| `z` | Sprout a triple bond |
| `v` | Sprout a 3-membered ring |
| `u` | Sprout a 4-membered ring |
| `7` | Sprout a five-membered ring |
| `6` | Sprout a six-membered ring |
| `9` | Sprout gem-dimethyl |

### Shortcut compatibility

Keybindings align with ChemDraw conventions where applicable.

## Roadmap / not yet supported

- **SDF (multi-molecule) interchange**: Multi-molecule import/export.
- **Pre-packaged Binaries**: Standalone installers (Chemvas is currently distributed via PyPI: `pip install chemvas`).
- **Chemistry backend**: SMILES insertion, Molecule Info, 3D preview, XYZ export, and reaction mapping are not in this version.

## Canvas Size

Use **File → Canvas Size…** to select A0–A5, Letter, Legal or Tabloid and
landscape/portrait orientation. Select **Custom** to enter the actual width and
height in millimetres (10–3000 mm per side). Orientation is disabled for Custom;
exchange width and height to rotate the paper. Resizing keeps all drawing objects
in place and supports Undo/Redo. Each document saves its own paper size.

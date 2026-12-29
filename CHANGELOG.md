# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Click or drag with Eraser next to Select to remove items in one undo step.
- Group top toolbar controls under Edit, Structure, Symbols, and Style.
  Headings hide automatically at narrow widths.

- Search Keyboard Shortcuts by key, action, or chemical label. Press Escape
  to clear the search and again to close the window.

### Fixed

- Keep repeated structure templates on the sheet and bring them into view at
  high zoom. Undo an insertion before undoing the note edited just before it.
- Restore ring fills when undoing a cut of atoms or bonds. Speed up Select All
  in drawings with many separate structures.
- Anchor pinch zoom at the gesture and preserve the fitted view at minimum zoom.
- Prevent shortcuts from interrupting formula subscripts or triggering
  unintended canvas edits.
- Block Replace Page when the replacement CDXML file has unsaved changes.

- Export straight reaction arrows with editable condition captions in CDXML
  figures. Keep conditions attached in Chemvas working documents.
- Preserve pasted soft line breaks in reaction conditions and explain how
  to correct unsupported formatting or overlong labels.
- Restore attached charge signs, formula subscripts and label placement when
  reopening CDXML. Keep explicit hydroxyl groups editable on stereo bonds.
- Open more external CDXML structures and preserve their native references.
- Erase items crossed during fast drags, restore fused-ring double bonds on
  undo and extend terminal alkynes and cumulenes along the bond axis.
- Keep long Open Recent entries on screen and show the full path on hover.
  Matching filenames retain the end of their folder path.

- Suggest an unused copy name when a new drawing would otherwise default
  to an existing CDXML file in the save folder.

- Keep the window title and unsaved marker in sync with the active canvas
  when switching canvases or closing one.

- Show shorter selection hints in narrow windows so rotation and deletion
  instructions stay visible. Hover for the full shortcuts.

- Swap custom canvas width and height directly without rounding imported
  dimensions. Preset sizes retain their own orientation setting.

- Keep Image Properties actions visible on short screens while editing dimensions.

- Keep the Note Appearance buttons visible on short screens by scrolling
  the settings when they exceed the available space.

- Keep arrow label actions in place when both editors show length warnings.

- Expand the atom label field when reopening long groups so the selected
  text can be reviewed before replacement. Limit the dialog to the screen.

- Keep Export and Cancel within reach on small screens and with larger fonts.
  The figure preview now uses a checkerboard to distinguish transparent areas
  from white without changing exported files.

## [0.36.0] - 2026-12-28

### Added

- Right-click a blank spot on the sheet and choose Paste Here to place
  copied structures, annotations or images at that spot. Keyboard paste
  keeps its usual offset where space permits and steps inward at the
  right and bottom edges of the page. When neither direction has enough
  room, repeated pastes cycle through the remaining space. Copies from
  outside a smaller destination page step inward from its nearest edge.
- While editing a note, use Ctrl+B for bold and Ctrl+I for italic
  (Command+B and Command+I on Mac). With no text selected, the shortcut
  changes the style of what you type next. Both commands appear in
  Help ▸ Keyboard Shortcuts.

### Fixed

- Arrow Labels now focuses the clicked label when opened from the context menu.
- Clicking an arrow shaft next to a bond now targets the arrow for copy
  and delete, keeping the nearby bond intact.
- Double-clicking an arrow label near a bond opens the clicked label
  field without selecting the nearby bond.

- Right-clicking a visible atom label now targets the atom even at a
  double-bond endpoint or when a neighboring bond was selected.

- Right-clicking an unselected bond now targets that bond for Cut and
  Delete even when it shares an endpoint with a selected neighbor.

- Right-clicking blank space or a different bond endpoint no longer
  opens the menu for the last highlighted double bond.

- Double-clicking a caption over an implicit carbon no longer selects
  the carbon along with the text.
- The bond direction tool ignores atom clicks, which could reverse an
  unrelated wedge or hashed bond with the same numeric ID.

- In Perspective, clicking a note selects the note and clicking an arrow
  label selects the arrow. Dragging either caption no longer rotates a
  nearby molecule, and Delete no longer removes it by accident.

- Rotating back to the original orientation in Perspective restores the
  exact starting coordinates and preserves Redo despite rounding errors.

- Perspective rotation now includes the final drag distance even when Qt
  skips a mouse move before release.

- Fast eraser strokes include the release point when the last pointer move
  is skipped. A stationary click still erases only the top item.

- Foreground notes and arrow labels now protect nearby structures from atom
  relabeling, bond clicks and drags, ring insertion, charge and radical marks,
  and structure hover shortcuts.

- Clicking blank space near a bond with the Atom tool now places a new
  label without changing a nearby atom that was not highlighted.

- Image Properties keeps the original aspect ratio at the size limits and
  saves the calculated dimension without rounding it to the displayed value.
  Returning to the original size no longer discards Redo through rounding.

- Pasting an external image repeatedly offsets the copies instead of
  stacking them at the same point. Paste Here still uses the chosen spot.

- Replacing the 3 in Fe³⁺ keeps the new digit raised, while replacing the
  whole ion starts on the baseline. The result is the same in either
  selection direction, including when composing a replacement with an
  input method in a note or reaction label.

- Conditions typed or pasted after a superscript ionic charge return to the
  baseline in notes and arrow labels. Pasting a replacement charge and
  conditions together keeps just the charge raised, including when
  restoring a deleted charge sign.

- In notes and reaction labels, typing another digit immediately after
  formatting a formula extends its subscript. Following letters return to
  the baseline.

- Inserting a missing element between two subscript digits now keeps the
  element on the baseline, as when correcting C₂₆ to C₂H₆.

- Replacing a selected superscript charge immediately after a formula count
  keeps the charge raised in notes and reaction labels.

- Committing a count and reaction conditions together through an input
  method clears the composition preview, including across line breaks.

- Editing long notes takes less work when many paragraphs share a style.
  Chemvas reuses recent style checks during each document conversion.

- Selecting a column in a note table and changing the font size or
  alignment leaves the other columns alone. The text toolbar reflects
  the selected cells so clicking Bold again turns it off.

- The formula button in a note table formats only the selected cells,
  including the last one. Formatting part of a long note skips unrelated
  paragraphs and no longer rereads the text before every digit.

- Open Recent keeps only the latest name for a drawing opened through
  multiple hard links. A folder that replaced a drawing no longer
  appears in the list.
- Moving a line or arrow fills the handle where it meets another
  endpoint and clears the fill when you move it away.
- Undo and Redo keep visible editing handles on the selected line, arrow,
  shape or orbital. You can adjust the same end again without moving
  the whole item. Handles you hid stay hidden.
- Replacing selected note or arrow-label text with an input method
  such as a Korean keyboard now restores the original text and its
  formatting in one Undo.
- The selection frame and rotation knob follow an orbital as you resize
  it or turn it using its handles.
- Dragging an orbital handle starts from the current size and angle.
  A small adjustment after resizing or rotating no longer resets the
  size or turns the orbital by a quarter turn.
- Extract Page and Replace Page ask for a different filename when an open
  drawing or its import source has moved but still uses the chosen path.
  This keeps a new extraction from opening an older drawing in its place.
- When replacing a formula in a note or arrow label, the new text
  starts on the baseline. Replacing just a subscript count with
  another number keeps it subscripted in either selection direction.
- The formula button in notes and arrow labels leaves ionic charges
  alone after a coefficient or before Korean text, as in `2Fe3+` and
  `SO42−와`. The oxygen count in sulfate still becomes a subscript.
- Align and Distribute keep charges and radical dots beside their atoms
  when you select a mark and a different part of the same molecule.
- Pressing Shift during a bond or chain drag no longer shows a second
  bond at the pointer. The preview still changes when you move the mouse.
- Zooming or scrolling the sheet away from a stationary pointer during
  a drag now keeps the drawing shown in the preview. Moving the pointer
  off the sheet still cancels the drag.
- Save As and Export keep the `(recovered copy)` label on long drawing
  names. If a recovered CDXML copy already exists, Chemvas suggests a
  numbered copy so you can keep both.
- Ring previews now follow Undo and Redo under a stationary pointer.
  After removing or restoring a bond, the next click places the ring
  where the preview shows it.
- Double-clicking a label below a reaction arrow now focuses the Below
  field, so typing immediately edits the label you clicked.
- Export Figure shows an unmarked carbon as C when the selection
  omits all of its bonds, just as Copy does.
- The window title shows the active drawing's name immediately and keeps
  literal `[*]` in filenames separate from the unsaved indicator.
- Save As and Export keep `.mol` and `.cdxml` inside imported and recovered
  drawing names, so a name such as `sample.mol (reviewed).mol` keeps its
  full stem when you save it as `sample.mol (reviewed).cdxml`.
- Repeated charge and radical marks now stay closer to their atom when
  the nearest positions fill up. Existing marks stay in place.
- Opening a MOL file now places charges and radical dots clear of nearby
  labels, bonds and other marks when space permits. A ninth charge sign
  no longer lands on top of the first one.
- With Select active, the highlight under a stationary pointer now follows
  the current atom or bond after keyboard moves, flips, rotations, Undo
  and Redo. Moving a structure away no longer leaves a circle behind.
- Copy and Cut show a C in the pasted fragment and clipboard image when
  an unmarked carbon loses all of its bonds in the selection.
- Opening a MOL file shows the C symbol on isolated carbon atoms so they
  remain visible on the canvas and in exported figures.
- Unbonded atoms and ions keep their spacing when you export a MOL file
  and reopen it at the same bond length.
- Moving or resizing an image in Image Properties scrolls it back into
  view if it would disappear offscreen, including within a group.
- Accepting Image Properties without edits preserves the original opacity
  and Redo history even when the displayed percentage is rounded.
- Export Figure now explains when rounding hides a height or font size
  limit violation and suggests a setting that fits the drawing.
- Export MOL now keeps every bond between selected atoms, including
  ring edges and stereobonds between separately selected bonds.
- In Structure Template search, arrow and page keys skip category headings.
  The preview stays visible and Enter inserts the highlighted structure.
- A newly drawn or pasted charge next to an atom label in an imported
  CDXML file no longer prevents saving the drawing after reopening it.
- Save, Save As, New Canvas and Close now use the bond length you
  just typed, even before you press Enter. Esc still cancels the edit.
- Undo and Redo bring a restored or moved selection back into view,
  even after panning away from the original edit.
- Nudging a selection with Shift+Arrow scrolls it into view without
  jumping across a drawing wider or taller than the window.
- Replace Page now keeps the canvas size you saved on an extracted
  CDXML page, including pages saved by earlier versions of Chemvas.
  Resizing leaves the drawing coordinates and other pages unchanged.
- Extract Page and Replace Page now open the save dialog for multipage
  CDXML files with long names. The suggested names keep the page number
  or edited label and avoid existing files.
- Esc in the bond length or atom field cancels the edit and returns
  keyboard shortcuts to the drawing. Changing tools after Esc no longer
  rescales the drawing or appends a shortcut key to the atom symbol.
- Recoloring one or more shapes keeps each fill’s opacity, so objects
  behind translucent shapes stay visible.
- Changing the outline style of several selected shapes now takes one
  Undo or Redo for the whole selection.
- Pasting into a zoomed or panned canvas scrolls to the new selection
  when it falls outside the view. The paste position and zoom stay the same.
- Placing charges on neighbouring atoms avoids existing signs when there
  is space. Clicking a bound sign with the Mark tool targets its own atom.
- Clicking a charge sign next to another now targets the visible sign.
  Erasing it no longer removes the atom behind the two click areas.
- Editing handles now follow lines, arrows, shapes and orbitals when
  rotating or flipping a selection. Dragging a rotated endpoint edits
  that end without moving the rest of the selection.
- Save and Save As now open for partially imported CDXML drawings with
  long file names. Chemvas shortens the suggested name as needed to fit
  the copy label, number and extension.
- When a plain-text paste extends a formula subscript in a note or arrow
  label, only the leading digits stay subscripted. The rest of the pasted
  text returns to the baseline, including any further lines.
- When a bond or a neighbouring atom label would obscure a new charge
  or radical, Chemvas now looks for a clear direction around the atom.
- Adding several charge signs or radical dots at the same point on an
  atom now previews and places each symbol separately.
- Newly placed plus signs, minus signs and radical dots move clear of
  the atom label when their ink overlaps a letter.
- Clicking an atom to add a circled charge now places the circle clear
  of the atom label in the chosen direction. Saved positions stay intact.
- Export Figure no longer adds extra whitespace around circled charges.
  Both Selection only and Whole canvas use the visible edge of the circle
  when fitting a figure to a fixed width.
- Opening a new canvas during a drag now cancels the unfinished edit.
  Releasing the mouse leaves the original drawing and its Redo history intact.
- Align and Distribute include the labels above and below reaction arrows.
  The dashed group outline also encloses the labels after pasting or rotating.
- Drawing a second branch at a small ring vertex now chooses an open
  direction, keeping the first bond and its style intact.
- Pressing 9 on a ring atom now places two separately editable methyl
  branches outside the ring instead of drawing one over the other or inside.
- Applying bold, italic, superscript or subscript to a mixed selection
  now styles all selected text, even across several notes. Applying the
  same style again turns it off.
- Clicking where a ring cannot fit now leaves the Ring tool ready to
  preview and place the same ring elsewhere.
- Arrow labels keep indentation and repeated spaces on the canvas and in
  exported figures, including when you edit multiline reaction conditions.
- A slight movement during a bond click now previews the bond that will
  actually be drawn, including when Shift is held.
- Zooming or scrolling while the pointer stays still no longer changes
  a selection or the end of a drawing when you release the mouse button.
- Copying or cutting overlapping reaction arrows keeps the same arrow on
  top when you paste them into the same drawing or another document.
- Dragging a selection back to its starting point now restores its exact
  position and keeps Redo, even near another arrow's endpoint.
- Export Figure restores your minimum font size check when you return to
  a whole-canvas PNG or SVG after previewing a selection, PDF or TIFF.
- Accepting the Atom Label dialog without typing now leaves an unlabeled
  carbon unchanged and keeps Redo available.
- A slight wobble while selecting atoms, bonds, notes or shapes no longer
  shifts the drawing or discards Redo. Drags at the system threshold now
  work consistently at fractional zoom levels.
- Pasting plain digits after a formula count in an arrow label now extends
  the subscript. Copying a selection with superscripts or subscripts still
  keeps its formatting.
- Dragging a bond to or from the far end of a label such as NH₂ or CO₂Me
  now connects to that atom without changing a nearby bond.
- Releasing the wheel button during a left drag no longer finishes a
  drawing, move, perspective rotation or eraser stroke early.
- Line angles and arc arrow previews now update when you press or release
  Shift during a drag, even while the pointer stays still.
- Undoing a color change to atoms or bonds now clears the modified indicator
  when the drawing matches the saved file. Reapplying the same color to
  atoms, bonds or individually colored charge marks keeps Redo.
- Drawing a bond or placing an atom label after moving the pointer quickly
  no longer changes the atom or bond you previously hovered over.
- Ring previews disappear when the pointer leaves the canvas. Choosing
  another ring in the toolbar no longer leaves the old preview on the page.
- Copying or cutting text between arrow labels in Chemvas keeps its
  subscripts and superscripts, including across line breaks.
- In arrow labels, inserting a symbol after a formula such as MnO₂ keeps
  the symbol and the text that follows on the baseline.
- Quick drags of arrow endpoints and shape handles now finish where you
  release the mouse. Returning to the starting point leaves the drawing
  and Undo history unchanged.
- Successive Alt+Arrow and Edit ▸ Rotate commands keep the same center.
  Turning an asymmetric selection back to its original angle also returns
  it to its original position.
- Choosing the current font or paragraph alignment again in a note keeps Redo.
- Aligning a selected line in a note leaves the next paragraph alone when
  the selection stops at the start of that paragraph.
- Canvas Size keeps custom dimensions when you switch to another size and
  back. Confirming the dialog no longer rounds unchanged dimensions in
  imported CDXML files or marks an unchanged drawing as modified.
- Quick drags of the rotation handle now turn the selection to the point
  where you release the mouse. Returning to the starting point leaves
  the drawing and Undo history unchanged.
- In a note, confirming the current font size or pressing a size button
  at the 6 or 96 pt limit no longer clears Redo.
- A dialog belonging to the current drawing, such as Open Error or About,
  keeps the note selection and text undo history when it takes focus.
- Cancelling Close Window, including cancelling Save As from the close
  prompt, keeps the selected text and undo history in the note being edited.
- Changing the zoom percentage or cancelling the zoom dialog keeps the
  current note selection and text Undo history.
- The note formatting buttons now follow the cursor when you move with
  the keyboard, paste rich text, undo an edit or use an input method.
- Rotating an equilibrium arrow or dragging either endpoint keeps each
  label beside the same reaction direction.
- The first click on the zoom percentage after entering a value resets
  to 100%. Dragging off the button cancels the click, and choosing Fit
  right after clicking the percentage keeps the page fitted.
- Saving CDXML previews keeps selected molecules and annotations selected,
  including when the save fails.
- Align and Distribute include a note's visible border and background
  padding, even when the note belongs to a group.
- Align and Distribute follow the outlines of rotated orbitals, including
  those in groups. Rotating a round orbital no longer shifts it out of line.
- Edit > Rotate now selects the angle field so typing a number cannot
  change the molecule. Enter or Rotate applies the angle. Esc returns to
  the drawing without rotating it. Undo works on the drawing after Rotate.
- Cancelling Open or using Save As, Export Figure or Export MOL keeps
  the active note's text selection, cursor and text undo history.
- Rotated orbitals keep their usual margins when copied or exported.
  Turning a circular orbital no longer shrinks it in a fixed-width figure.
- Shapes with no outline or visible fill no longer add blank space to
  copied images. They remain editable when pasted into Chemvas.
- Opening a saved blank note and leaving it untouched now keeps it in
  the drawing. Undoing text added to it also preserves its group.
- Clearing a note and saving before leaving its editor no longer leaves
  a blank note in the file or marks the drawing as changed on exit.
- When you keep typing in a note after saving, Undo returns to the saved
  text before undoing earlier edits.
- File > Open cancels an unfinished drag. Returning to the drawing no
  longer moves the selection with the mouse button up.
- Redoing an image insertion or a paste from another app reselects the
  image without also selecting artwork picked after Undo.
- When rendering imported CDXML, Chemvas now checks for space on the
  opposite side or above an atom if a triple bond blocks its charge sign.
  Manually positioned charges keep their placement.
- A lasso or marquee around one note in a group of notes selects the
  whole group. Cut, Copy and Delete keep the notes together.
- A fully transparent image no longer adds padding to a copied figure or
  trips the image size limit when copied alongside visible artwork. The
  original image stays editable when pasted into Chemvas.
- Copy and Export Figure no longer add blank margins around notes after
  turning off the border or setting the background to 0% opacity.
- Saving a drawing with orbitals keeps the active note's cursor and its
  Undo and Redo history.
- Saving while a new note is empty keeps the text cursor ready without
  saving a blank note. Leaving it empty no longer prompts to save changes.
- Redo after a paste restores the selected atoms, individual bonds and
  annotations of the copy. Deleting that selection leaves the original intact.
- Undo after Delete or Cut restores the original selection, including atoms,
  bonds, notes and arrows. A second Delete acts on the same set even after
  selecting other objects between Delete and Undo.
- Scheme layout keeps the original font names and labeled arrow previews
  when a substitute system font changes their size. The first-scheme repair
  example now passes its integrity check on Linux without Arial.
- Open Recent displays ampersands in file and folder names so `R&D.cdxml`
  and `RD.cdxml` are distinguishable.
- In notes and arrow labels, continuing a formula such as H₂ with O or
  adding conditions after MnO₂ returns to the baseline. This also works
  with input methods and plain text paste. Extra count digits stay subscripted.
- Pasting a Chemvas selection activates Select so the first drag moves the
  copy. With Bond active, dragging a pasted atom used to add a bond.
- A selected orbital no longer has a black rectangular border in exported
  figures. Both Whole canvas and Selection only keep the orbital's outline.

## [0.35.1] - 2026-12-27

### Fixed

- A bond on the right of a formula such as C₆H₅, C₆F₅ or C₂H₅ meets the carbon
  of the turned label ("H₅C₆"). It was cut short, ended above the count, or was
  missing. Existing drawings with such labels look different when opened.
- `OH`, `NH2` and `CH3` at the end of an upright bond stay on one line. The
  hydrogens were put above or below the element, where they could run into a
  neighboring atom. An `NH` between two bonds still puts its H above or below.
  Existing drawings with such labels look different when opened.
- `compose-document` turns a molecule drawn from SMILES by 90 degrees when
  labels overlap in every other candidate drawing and the turn helps.

## [0.35.0] - 2026-12-26

### Added

- **Help ▸ Keyboard Shortcuts** lists the keys for tools, atoms, bonds and the
  selection. The list can stay open while you draw.
- The Atom options offer C, H, N, O, F, P, S, Cl, Br and I as buttons beside
  the field, and the Ring options have a flat cyclohexane next to the chairs.
- An empty page shows a short hint on how to begin. It goes away with the first
  object and is never part of an export.
- **H₂** in the Text options and **H₂O** in the Arrow Labels dialog subscript the
  numbers of formulas in one step, so `H2SO4, 10 mol%` reads "H₂SO₄, 10 mol%".
  They act on the selection, or on the whole text without one. Names such as TS1
  and charges such as Fe3+ stay.
- Draw molecules from SMILES in `compose-document`. Composition version 3
  adds a `molecules` array of `{"smiles": ..., "x": ..., "y": ...}` entries;
  positions are optional, and without them the molecules are set in a row.
  Each molecule is drawn with Kekulé bonds, wedge and hash bonds at defined
  stereocentres and hydrogen-bearing heteroatom labels, using the candidate
  drawing with the fewest layout warnings. The command rebuilds every drawn
  molecule and compares it with its SMILES before writing, and the report
  lists each molecule's atom ids, bounds and undefined stereo. Versions 1 and
  2 are unchanged ([ADR 0094](docs/adr/0094-smiles-molecules-in-compositions.md)).
- `check-layout` reports three more drawing problems. `obscured-bond` flags a
  bond whose own atom label hides most of it, such as an explicit `NH2` to the
  left of its wedge. `overvalent-atom` uses the editor's valence warning, for
  example for a carbon whose bond orders sum to 7. `uneven-bond-length` flags a
  bond far shorter or longer than the typical bond in its structure. The checks
  run only without `--sheet-only`. The examples report these warnings for
  review and do not try to repair them.

### Changed

- Group labels on the left of a structure read towards their bond in more cases:
  `CN` shows as NC, `CHO` as OHC, `CO2Et` as EtO₂C, `OTBS` as TBSO, `NHBoc` as
  BocHN, `B(OH)2` as (HO)₂B and `N(CH3)2` as (H₃C)₂N. Before, the bond ran to the
  wrong atom of the label or into its middle. A label typed for the left, such as
  `PhO`, `EtO2C` or `HOCH2`, turns the same way when it is on the right. Names
  such as THF and DBU and groups with two possible ends, such as NCS, stay as
  typed. Labels in existing documents show the new order; the stored text does
  not change.
- Notes and arrow labels in new documents are black like the bonds and atom
  labels instead of dark gray. Existing documents keep their color, and text pasted
  into a document takes the color of that document.
- Both lines of a C=O and of other centered double bonds now reach the bonds
  beside them, and those bonds close the corner between the lines. Before, the
  double bond seemed to float above its carbon. The wide end of a wedge follows
  the bond it meets instead of sticking out past it. Existing documents show the
  new ends; atoms and bonds do not move
  ([ADR 0096](docs/adr/0096-centered-double-and-wedge-junctions.md)).
- `compose-document` and structure import put a new charge at the upper right of
  its atom when no bond is close, otherwise on another free side, and outside a
  ring. A single minus sits beside the top of a one-letter label. Marks already
  drawn in a document stay where they are. A charge that a CDXML file stores
  without drawing it is rendered at the new place.
- Orbitals are drawn as drop-shaped lobes that point where they should. The
  lobes of sp2, sp3 and d orbitals all lay flat before, so sp3 and d looked like
  a pair of p orbitals. Orbitals in existing documents change with them; their
  position, scale and rotation do not.
- Parentheses are circular arcs, and braces have straight arms and one point.
  Existing documents show the new outlines too.
- A minus charge is as wide as a plus instead of a short hyphen.
- The orbital, bracket and bold icons show what the tools draw, and the Brackets
  options list the pairs, the left brackets and the daggers in that order.
- Messages use flat icons in the colors of the app. Number fields in dialogs
  are as tall as the lists beside them, and both panels of the structure
  template dialog end at the same height.
- The Bond options name the length field, and the size in the Text options looks
  like the other fields.
- Menu arrows sit beside the label or icon they belong to, and bordered option
  groups no longer have an extra line between them.
- The Arrow options show which preset is in use, a custom color appears beside
  **More colors…**, and the options no longer shift sideways when you change
  tools. Enter in the bond length or atom field returns the keyboard to the
  drawing, so tool keys work at once.
- Note Appearance dims the fill and border rows that are switched off and shows
  the fill opacity in percent. The atom label prompt matches the other dialogs.
- The Insert menu lists **Image...** and **Structure Template...** without
  repeating "Insert", and the arrow called Dotted is now named Dashed, as it is
  drawn. More tooltips name their keys.
- The pointer shows what it can do: a cross for the drawing tools, a text
  cursor for notes, resize arrows on handles, a hand on the rotation knob and a
  move cursor over a selection.
- One click on an arrow, line or orbital shows its handles. Handles are easier
  to grip, without being drawn larger, and the middle of a short arrow still
  moves it.
- The selection frame encloses everything its knob turns, notes, shapes and
  images included, with the same margin on every side. The status bar says how to
  move and rotate the selection.
- The Line tool shows the angle while `Shift` locks it, and the bond count of a
  chain is a badge like the angle's.
- Save, Export and Open start in the folder of the latest drawing, and a new
  drawing suggests its own name. File problems are explained in plain sentences,
  questions name their action, such as **Replace** or **Recover**, and reading
  or writing a file shows a busy pointer.
- Right-clicking the canvas opens a menu with the commands that fit what is
  under the pointer: Cut, Copy, Paste, Delete, Group, Flip, Align and so on.
  Right-clicking inside a selection keeps all of it. Marks and double bonds
  list their own choices first.
- The Edit menu shows the keys of its commands and offers **Delete**. Cut, Copy
  and Delete are dimmed while nothing is selected. Actual Size, Zoom In and Zoom
  Out show the usual zoom keys; F5, F7 and F8 still work.
- A page that is shown whole stays centered and no longer has a scroll bar
  beside it. The bars come back when you zoom in or when something lies off the
  page.
- Cut, Copy, Paste and Select All in the Edit menu act on the number while you
  type in the bond length or rotation field, not on the drawing.
- The hints in the status bar say what to do in plain sentences, and the Shape
  tool has one.
- The bond length and rotation fields hold their arrows inside the field, and
  whole lengths read `20 px` rather than `20.0 px`.
- Dialogs share one layout: labels sit in a column left of their fields, with
  the same margins throughout, and explanations are set in a quieter gray.
  Numbers drop the zeros that say nothing, so an image is `120` wide rather
  than `120.0000`; the stored value is unchanged. Check boxes, submenu arrows
  and lists match the rest of the window, and the structure template dialog's
  button says **Insert**.
- A new window and a newly opened document show the whole page, at no more than
  100%, and keep it fitted as the window is resized until you choose another
  zoom. Before, the page opened at 100% with its lower edge cut off.
- The status bar shows only what the rest of the window does not: the tool hint,
  the selection when there is one, the grid and the zoom. The tool name, the
  canvas name and "Selection: None" are gone, and save and open messages give
  the file name instead of its full path.
- The Select tool has a pointer icon, the hash bond icon is legible, the tool
  bar separates its groups, every option bar marks the active choice the same
  way, and the default button of a dialog is filled with the accent colour. The
  menu bar on Windows and Linux follows the light theme of the window.
- The arrow presets are labelled Default, Bold and Fine, and the line width and
  head size buttons show that they open a slider. The line, shape and orbital
  choices are framed like those of the other tools. Colour swatches are smaller,
  and the picked one is marked on every colour. The text page shows the size a
  new note will have, where it showed a dash.
- The outline of a selected note follows its text, or its box when it has one,
  and so no longer runs into the frame around the structures above it.
- Saving and composing documents with many separate molecules is much faster:
  the overlap check between molecules now measures each label once. A document
  of 30 aspirin molecules took about 2 seconds instead of 16.

### Fixed

- A dashed arrow has a whole head. The dashes ran on into the head and cut it.
- Right-clicking a selection no longer deselects it.
- Typing a number right after opening a dialog such as Set Zoom, Image Properties
  or Note Appearance replaces the old one. Before, the digits were added to it, so
  typing `150` over a 94% zoom gave 194%.
- Commands that open several scenes in one run, such as `compose-document`, no
  longer risk a rare crash in Qt while creating the next one.
- On macOS, pressing Enter in the Export Figure dialog cancelled it. Enter now
  chooses Export. The Arrow Labels dialog had Cancel as its default button; it is
  now OK, and Enter still starts a new line in a label.
- The selection outline leaves room around double and triple bonds instead of
  running along their outer lines.
- The selection outline no longer cuts through labels of more than one letter,
  such as `OH`, `Cl` or a stacked `O` over `H`.
- Branches drawn outside a ring no longer change how a double bond reads. In a
  macrocycle, a methyl group on a ring alkene could be shown on the wrong side
  of the double bond, so E and Z could not be told apart. Such a branch now
  stays where its coordinates put it.

## [0.34.0] - 2026-12-23

### Added

- Draw wavy single bonds with the Bond tool. Shift-drag with Single to grow a
  zigzag chain. Alt-drag on empty canvas with Select to draw a freehand lasso.
- Insert 31 named structures from **Insert ▸ Insert Structure Template…**,
  with a template search and a preview. Secondary ring nitrogens show their N–H
  bonds explicitly.
- Edit one page of a multipage CDXML file at a time. **File ▸ Multipage CDXML**
  extracts a page into a single-page file and replaces it in a new multipage
  file, and `examples/cdxml_pages.py` provides `list`, `extract` and `replace`
  for scripts. Source files are never changed, existing outputs are never
  overwritten, and Chemvas still opens only one page per document. The page
  dialogs preview the current page, with a fallback, and after a successful
  replacement you can open the containing folder.
- Export 20 verified group labels, including `Et`, `Boc`, `OAc`, `OTf` and
  `PPh3`, to CDXML as expandable nicknames. `Ac`, `Ts` and `Ns` are still
  refused on export. Save single wavy bonds as native CDXML wavy bonds.
- Add examples for checking and repairing publication figure layouts,
  including multistep and branching reaction schemes.

### Changed

- Move **Insert Image…** and **Insert Structure Template…** from the File menu
  to a top-level **Insert** menu. The action labels are unchanged.
- Show fill and border swatches in Note Appearance and use consistent arrow label format
  buttons.
- Draw inward-pointing branches outside the ring when space permits. Rotate
  crowded terminal bonds to separate labels and center ordinary non-ring
  double bonds to heteroatoms by default. These display adjustments preserve
  the molecular coordinates used for MOL export.

### Fixed

- Decide a Shift-drag chain by the last visible drag preview. Changing Shift
  without another mouse move before release no longer switches the result.
- Polish the interface. Show the selected template and page as visible
  selections, disable inputs that do not apply, and keep menu items available
  only when they can act. Order native dialog buttons by platform convention,
  show shortcut hints, and keep the status bar readable in narrow windows.

## [0.33.1] - 2026-12-23

### Fixed

- Keep short stereobonds visible beside isotope labels. Preserve hydroxyl
  oxygen masses and show missing native charges and radical dots in figures.
  Show both electrons when a triplet label already contains one dot.
- Reject newly collapsed bonds in composition and graph patches. Full
  `check-layout` also flags coincident atoms, missing bond ink, overlapping
  bonds on the same ray and hidden carbons in straight single-bond chains.
- Refuse ambiguous `Ar` labels and wavy bonds on MOL export to avoid
  silently changing the molecule.
- Keep autosaving other drawings when one snapshot cannot be serialized or
  exceeds its size limit. Keep its last recovery copy and clean up failed writes.
  Retain the latest published snapshot if a save reports a late error.

## [0.33.0] - 2026-12-14

### Added

- `check-layout` now warns when visible bonds overlap without sharing an
  atom. These warnings return exit status 1. Review intentional crossings
  using the reported atom IDs.

### Fixed

- Connect solid wedge tips to the stereocenter while preserving label clearance.
- Keep incident bonds close to the element symbol in branched isotope
  labels by moving the mass number clear of the strokes.
- Place automatic oxygen minus signs closer to their labels and use
  available space beside charged isotopes in `compose-document`.

## [0.32.0] - 2026-12-14

### Added

- Compose, inspect and patch isotope labels such as `¹³C` with the CLI.
  New CDXML exports store the atomic number and mass in `Element` and
  `Isotope` for single-isotope labels and show the mass as a superscript.

### Fixed

- Align isotope labels on the element symbol and shift the mass away from
  incoming bonds. In `compose-document`, terminal double bonds such as
  `¹³C=¹⁸O` now center both strokes between the two visible labels when
  the style is omitted.
- Give new attached marks more room around multicharacter labels such as
  left-facing `H3N+` in `compose-document`. `check-layout` now reports
  `charge-atom-overlap` when an attached plus or minus sign overlaps an
  atom label, including its own.
- Show an isolated carbon that `compose-document` creates without an
  `explicit_label`. It no longer disappears from `render-document` or leaves a
  floating charge or radical mark. An explicit `explicit_label: false` still
  hides it, bonded carbons keep their implicit default, and no hydrogens are
  inferred.

## [0.31.8] - 2026-12-14

### Fixed

- Keep centered dotted bonds centered. Respect explicit double bond sides
  near other atoms and preserve automatic placement on paste.
- Show native double bond positions relative to the CDXML endpoints in
  the context menu. Allow an explicit Left selection even when automatic
  placement draws the second stroke to the right.
- Keep edited and newly drawn bonds on the same side after saving or
  pasting. Copy spacing, dot intervals, bold widths and hatching for the
  current bond style.
- Preview new bonds with the native spacing used when the drag ends.
- Keep the document font size, color and alignment for newly added captions.
- Account for dot size and the corners of joined bold bonds during caption reflow.
- Check captions against the inside of a ring and the shortened ends of
  double bonds using the same geometry as the canvas.
- Keep default and custom label fonts together when saving pasted structures.
  Preserve signed element labels in enhanced stereo groups on copy.
- Roll back unsupported image property and stacking changes before they
  can prevent a native document from saving.
- Refuse image insertion, pasted annotations, arrow labels and rectangle
  styling that a preserved CDXML document cannot save. Keep the previous
  drawing and its Undo and Redo history available.
- Copy double and bold bonds and right-anchored atom labels from Chemvas
  exports. Stop Cut before it removes a label with unsupported formatting.
- Allow copying an explicit OH or NH2 label after removing its neighbour
  when the remaining hydrogen count agrees with the saved structure.
- Check caption movement against the painted extent of bold and multiple
  bonds so a new overlap cannot hide beside the bond axis.
- Roll back unsupported native transformations before committing a menu
  action or a drag. A rotated caption can no longer prevent the next save.
- Keep label offsets, font families and plain text on native clipboard
  transfers. Ignore obsolete label styling after replacing an atom.
- Preserve inherited bold widths and multiple-bond spacing across documents.
  Use the actual bond length when drawing percentage spacing.
- Check moved captions against arrowheads, bold shafts, equilibrium arrows
  and rectangle outlines. Leave the inside of an unfilled rectangle free.
- Undo a perspective rotation automatically if its coordinates would prevent
  saving the CDXML document.
- Preserve the typography of charged labels and the reading order of split
  formulas on paste. Allow copying a carbon after hiding its label.
- Keep line widths, wedge hatching and implicit bond dimensions when moving
  structures between documents. Draw triple bonds at their specified spacing.
- Account for fractional bond orders, default double bond placement, legacy
  ovals, orbitals and thick rectangle corners when moving captions.

## [0.31.7] - 2026-12-13

### Fixed

- Protect reaction atom maps and bracket membership before deletion or Cut.
  Allow deleting a former attachment after replacing a contracted label.
- Reject unsupported native connections and element changes before recording
  an edit. An explicit zero radical no longer blocks a supported change.
- Preserve Substituents, RingBondCount and Unsaturated on transfer. Ignore
  obsolete isotope information after an element change.
- Refuse incompatible wrapping and caption measurements that would move
  text off the output page during CDXML layout correction.
- Keep ring-dependent queries meaningful when copying a selection. Block
  Cut when unsupported native attributes would disappear.
- Check OH and NH2 against the edited bonds before recording a change.
  Keep the written hydrogen count when adding a compatible first bond.
- Refuse unsupported native insertions before they can block later edits.
- Save and reopen grown structures when equal-colour bonds meet at an atom.
  Keep protection for crossings and visible changes in stacking order.
- Check oblique wrap limits using measured geometry. Reject newly introduced
  caption collisions with atom labels, bonds and graphics before writing.

## [0.31.6] - 2026-12-13

### Fixed

- Recheck the destination and its contents after overwrite confirmation
  for Save As, MOL and figure exports.
- Stop Cut, Delete and the eraser before removing bonds still needed by
  native attachments, circular bond order or crossing references.
- Allow copying the remaining structure after removing a crossing bond owner
  or editing a stereo group. Drop obsolete circular order on partial copies
  of a newly branched structure.
- Reject layout measurements with changed stroke widths, visibility or
  caption line spacing, including inherited changes.
- Keep overlapping bonds in the same drawing order after Undo and Redo so
  a structure that saved before Undo can still be saved after Redo.
- Keep explicit element identities and label attachment offsets on copy.
  Clear obsolete offsets on relabeling and stale circular bond order when
  an added neighbor changes the set of bonds.
- Keep complete And and Or stereo groups distinct on repeat paste.
  Reject partial group cuts. Preserve bond queries and crossing references.
- Reject incompatible chemistry and additional artwork in CDXML layout
  references. Check curve colors when recovering a native palette.

## [0.31.5] - 2026-12-13

### Fixed

- Protect partially imported originals across windows. Check both the chosen
  filename and its link target before saving or exporting a figure or MOL.
- Preserve charged atom geometry, attachment order, secondary bond display
  and circular bond references across supported CDXML edits and transfers.
- Keep OH, NH2 and generic labels editable when copied on their own.
  Preserve omitted hydrogen counts on unchanged labels.
- Reject unsupported bond and ring growth on pasted structures before
  recording an undo step.
- Check page colors during palette recovery. Include size changes and
  affected character counts in the font report from `review-cdxml`.
- Prevent Cut from changing elements into generic groups. Check hydrogen
  labels against the original fractional order of wedge and hash bonds.
- Keep atom geometry and ordered bond references when copying intact
  structures. Preserve separate working components on repeat paste.
- Refuse unsupported edits to pasted chemistry before they block saving.
  Keep the previous undo step available.
- Protect open documents during MOL export and prevent a second open
  request from creating a duplicate window during an import prompt.
- Reject invalid parent paths before switching to an open document.

## [0.31.4] - 2026-12-13

### Fixed

- Test native selections in a temporary canvas before Cut removes them.
  Preserve explicit hydrogen counts and stereo descriptors when transferring
  intact structures. Keep circled charges from appearing twice.
- Keep explicit hydrogen counts distinct from stereo descriptors during
  movement and editing. Refuse conflicting atom labels before Cut.
- Allow neutral OH and NH2 edits on pasted atoms. Preserve existing
  abbreviations when pasting native chemistry into a working document.
- Preserve edited OH and NH2 atoms on repeat copy. Check plain element
  labels against retained native elements and prevent a second transfer
  from restoring hydrogen counts cleared by a bond edit.
- Allow changes to bond styles in separate working structures after a
  native paste. Check whether a new connection can be saved before
  committing it to history.
- Restore MOL export after the last pasted native structure is deleted
  from a working drawing, including after saving and reopening it.
- Reject directory-style output names before path normalization and refuse
  to replace special files during export. Reject Windows path components
  ending in a dot or space.
- Keep recovery records readable after closing a protected import. Preserve
  the last autosave if shutdown interrupts unresolved document prompts.

## [0.31.3] - 2026-12-13

### Changed

- Batch bond updates during paste, undo and redo to keep large drawings
  responsive. Simplify the temporary selection outline for large structures.

### Fixed

- Preserve fractional bond orders and supported single-port contracted
  structures when copying between documents. Refuse unsupported structures
  and conflicting charge symbols before Cut can delete the selection.
- Keep a single charge sign for plain charged element labels. Preserve
  bold and dotted double-bond placement in native CDXML and reject
  incompatible bond styles during editing, patching and paste.
- Preserve directional bonds, group membership and ring fills during atom
  merges. Undo now restores the original endpoints. Refused merges leave
  the document and its history unchanged.
- Reject invalid save paths, protect existing session files during recovery,
  and preserve fractional caption rotations in CDXML.

## [0.31.2] - 2026-12-13

### Changed

- The Apple Silicon installer now bundles Python. Enrolled Macs can update
  Chemvas from stable PyPI releases while the app is closed.
- Split CDXML graphics, note layout and shared writing utilities into
  separate modules.

### Fixed

- Keep the latest recovery state after undo even when an old snapshot is
  locked. Retry cleanup separately and show a notice while it is pending.
- Open and save the intended file when a path crosses a directory symlink
  followed by `..`. Check Save As destinations for changes during writing.
- Create new files on volumes that support exclusive rename but lack hard
  links, while still refusing to overwrite existing files.
- Reopen small CDXML pages exported at bond scale without changing the
  drawing scale.
- Move linked charge symbols with patched atoms. Preserve new note rotation,
  leading line breaks and existing caption metadata in native CDXML.

## [0.31.1] - 2026-12-11

### Changed

- Show the Backspace and Delete keys in desktop deletion guidance. Remove the
  unused ACS, Paper Thin and Paper Bold text presets.

### Fixed

- Undo and redo now recover only the commands that actually ran when a nested
  edit fails and the history backend requests inverse recovery.
- Direct CDXML serialization validates atom-label bindings before writing.
  Invalid bindings raise the same export error as preflight, including for
  documentary aryl captions.

## [0.31.0] - 2026-11-25

### Added

- Assemble one-step reaction diagrams from local molecule geometry and reaction roles. Use `--max-width-pt` to pack components by their painted contours.

- **`render-document` graph-only preprocessing**: eligible external standard
  CDXML is laid out with RDKit and neutral phenolic ``OH`` labels are added
  without a separate prepass command. Runtime dependency on RDKit is declared;
  coordinates are preserved when every atom already has ``p``; partial geometry,
  unsupported stereo/query nodes, and dangling references are rejected
  ([ADR 0075](docs/adr/0075-standard-cdxml-graph-depiction.md)).

### Fixed

- Preserve nonpainting native ring curve records when rendering and assembling reaction diagrams.

- Re-check the saved file immediately before replacing it on Save. Another
  program's save that lands after the pre-save check, while Chemvas is still
  building the CDXML, is no longer overwritten: Chemvas leaves the file as is,
  keeps the drawing unsaved and reports the conflict. The check narrows the
  window to the final rename and does not lock the file against other programs.

## [0.30.1] - 2026-11-17

### Fixed

- Preserve fractional native CDXML caption sizes and explicit normal, bold and
  italic runs in the canvas and figure exports, avoiding whole-pixel size
  rounding that could make body text heavier. Display native text using the
  same glyph outlines as exports while keeping Qt's caret during note editing.
  Retain existing pixel-sized editing snapshots without changing their saved
  typography.
- Keep native caption sizes, mixed faces and placement through whole-note copy,
  paste and save/reopen; keep note padding and border widths in scene units
  after precise text layout. Minimum-font SVG/PNG checks measure native atom
  glyph runs directly, including scripts, while retaining the size thresholds
  ([ADR 0074](docs/adr/0074-preserve-detached-native-caption-layout.md)).
- Honor inherited CDXML `HashSpacing` for equal dash and gap lengths on imported
  drawing strokes, with flat caps and head-to-tail phase on editable native lines.

## [0.30.0] - 2026-11-17

### Added

- Import qualifying page-level ChemDraw ``<group>`` elements as editor groups so
  members move together. Save keeps the native ``<group>`` while an editor group
  still contains every remaining mapped member, including after expanding
  membership, and unwraps it only when none does. Unwrapping copies the group's
  inherited styles onto its direct children and refuses the save rather than
  drop unsupported group attributes, group metadata or native references to the
  group. Nested groups, groups with unbound objects and groups in older
  snapshots stay XML-only; new Chemvas groups and members added to a mapped
  group remain in the embedded snapshot only
  ([ADR 0073](docs/adr/0073-native-cdxml-groups.md)).

### Changed

- Open native ChemDraw black `RectangleType="Plain"` rectangles with a positive
  solid outline as editable shapes. Move, resize and delete write back to the
  original `<graphic>`; adding a fill or changing the outline is refused before
  the file is replaced. The canvas draws the outline at the regular shape width,
  while the saved file keeps the native `LineWidth`. Coloured, styled, rotated
  and linked-fallback rectangles stay raster.

## [0.29.1] - 2026-11-17

### Fixed

- Honor CDXML's default foreground (palette index 3), inherited colors and
  absolute black/white indexes 0/1. Adding the first custom color to a native
  document now preserves its implicit background and foreground palette slots.
- Render numeric CDXML curve closure, fill, bold, dash and arrow flags, and
  explicit solid fills. Reject malformed or unsupported curve styles instead
  of silently displaying a different outline.
- Import and preserve ChemDraw's filled curves and rounded rectangles with zero
  outline width. Native saves retain the established paint order when ChemDraw
  omits atom-label ranks or shares arrow ranks with superseded graphics.
- Preserve ChemDraw's fragment and group paint-order slots when saving native
  documents, preventing colliding bond ranks from hiding chemistry behind fills.
  Retain zero-width filled rectangles' native corner radii and display their
  rounded corners using the document line width, as ChemDraw does on reopening.

## [0.29.0] - 2026-11-14

### Added

- Edit plain ChemDraw filled rectangles and circle-filled ovals in preserved
  CDXML documents as vector shapes when local outline width is zero or
  omitted.

### Changed

- Remove the duplicate `CanvasRuntimeState.history_state` alias;
  `CanvasHistoryService.state` remains the single undo/redo stack reference,
  and `DocumentSavepoint` captures history state only through its explicit
  `history_service` argument.

### Fixed

- Reconfigure real `TextIOWrapper` `stdout` streams to UTF-8 for recognized
  headless CLI commands so redirected non-UTF-8 Windows streams preserve
  non-ASCII paths and text (such as Korean or emoji) in JSON output without
  failing after output files are written.
- Save and Save As cancel an unfinished pointer gesture before writing or
  opening the save dialog, so a mid-drag shortcut no longer persists
  uncommitted edits or marks the document clean.
- Close window and tab prompts cancel an unfinished pointer gesture before
  checking the saved-document dirty flag, so a mid-drag Cmd+W or Cmd+Q on a
  clean saved drawing no longer shows a spurious Save Changes dialog.
- Escape while placing a ring template cancels the preview and returns to
  Select, keeping the toolbar, status bar, and context options in sync.
- Apply toolbar and context-bar tool choices when assistive technology
  activates a checkable button through Qt's accessibility toggle path, not only
  through mouse click or keyboard shortcuts.
- Re-apply the active Color swatch to a new selection when assistive technology
  activates the already-checked preset swatch, without changing the displayed
  preset or adding an extra undo step.
- Reset the status-bar zoom readout to 100% when activated through Qt's
  accessible click path, without intercepting delayed single- or double-click
  mouse behavior or changing document state or undo history.
- Retain destination paragraph line spacing when pasting or dropping plain
  text or HTML into a note via Cmd+V/Ctrl+V, Edit > Paste, or drag-and-drop,
  preserving rich character formatting and single-step undo with caret
  restoration without recording an undo step for a no-op paste.
- Preserve allowlisted note headings (`h1`–`h6`), preformatted blocks (`pre`),
  and bounded tables (`table`, `tr`, `td`, `th`) with sanitized styles,
  validated integer table/cell attributes, and repeated spaces across
  working-document save, restore, and copy, while stripping external-resource
  and active attributes, flattening oversized or ambiguous table-bearing markup
  to cell text while keeping safe inline formatting, and continuing to refuse
  strict native CDXML table export. The table grid preflight matches Qt span
  placement on strictly nested saved markup; live paste and drop are unchanged.
- Keep native CDXML rectangles, ovals, brackets and curves at their exact
  stroke width. Their raster projection rounded a 0.6 pt stroke to 0.5 pt.
- Draw ChemDraw Bold lines, arrows, curves, rectangles and ovals at the
  document's BoldWidth instead of LineWidth, as ChemDraw does. Arrowheads stay
  sized by LineWidth, and Bold dashed lines keep the LineWidth dash period.
- Open ChemDraw CDXML files whose formula or molecular-weight captions are
  linked chemical properties. The caption opens as ordinary text and the link
  is preserved; editing or deleting the caption, or deleting part of its
  structure, drops the link and keeps the caption as plain text.
- Keep native highlights behind overlapping chemistry when distant objects have
  lower Z values, while retaining foreground drawings over nearby bonds.
- Fix working-document CDXML saves that retained ambiguous missing or duplicate
  paint-order values. Where the live scene establishes an order, assign unique
  positive INT16 Z values while preserving native chemistry, graphics, and
  references. Refuse ambiguous overlapping order before replacing the file.
- Preserve native atom-label formatting when CDXML text runs are indented,
  retain high-precision caption font sizes through HTML sanitizing, and keep
  explicit node label display separate from automatic token reordering while
  preserving authored text anchors.
- Preserve plain native atom labels when CDXML omits a run's font face, while
  retaining explicit formula and subscript/superscript styles.
- Update English and Korean export, reference, and image documentation to match
  desktop Save/Save As CDXML working documents, CLI-only native CDXML export and
  reviewed label bindings, the 1200 DPI Figure Export ceiling, and 0–100% Image
  Properties opacity, align the Export Figure status tip (SVG/PDF/PNG/TIFF, not
  CDXML), and show dialog-oriented Export Figure preview errors with native
  accessibility name and description exposure that clears when settings are
  valid.

## [0.28.0] - 2026-11-04

### Removed

- The experimental browser editor (`chemvas --ui web`), which was never
  distributed, has been retired; Leaf opens `.cdxml` documents in the desktop
  app instead. `chemvas --ui web` now exits with a message saying so, and
  `--ui qt` is still accepted. See ADR 0068.

### Added

- Show a notice when a document uses fonts that are unavailable and the
  desktop app displays substitutes.
- Define equal desktop release acceptance for Windows, macOS and Linux, with
  public CDXML documents for repeatable editing and export checks. Native bundle
  installation acceptance remains pending.

### Security

- ``review-cdxml`` and the render layout reference now reject internal DOCTYPE
  subsets like the document importers, and an internal subset after a quoted
  literal containing ``>`` is now rejected everywhere.

### Fixed

- Save native CDXML after undoing deletion of newly attached atoms, retain
  explicit carbon labels, and keep centered or right-aligned captions anchored
  when edited and reopened.
- Preserve the source font when saving edited native CDXML captions.
- Reject new bonds to retained native CDXML fragment and nickname definitions
  with undo guidance before replacing the file, instead of losing their internal
  attachment mappings. Ordinary atom additions and supported explicit label
  replacements remain available.
- Preserve native CDXML fragment and nickname attachment mappings and bond-label
  attachment offsets when restyling existing bonds, including order changes and
  reversed direction. Offsets follow their original endpoint; stereo descriptors
  and ordinary atom coordination are still invalidated conservatively.
- Reject a retained CDXML source whose atom or bond bindings name records
  missing from its baseline, bind an atom to anything but a top-level native
  atom node, or bind a bond to anything but a native bond joining its atoms'
  nodes. Saving such a snapshot previously failed with an internal error or
  moved and rewrote the wrong native objects; it is now refused when the
  document is opened or saved.
- Undoing the deletion of an imported CDXML arrow or caption now redraws it with
  its native line width, arrowhead geometry and caption placement instead of the
  editor defaults, including when it was deleted as part of a group.
- A failed document replacement now restores an imported CDXML document's
  retained source, item bindings and native arrow styles, instead of failing
  its own rollback check and leaving a blank canvas.
- Keep ChemDraw stereo descriptors (``AS``, ``BS``, ``CIP``) when saving an
  imported CDXML after recoloring atoms or bonds or moving a double bond's second
  line; a recolored bond now writes only its new color. Edits that can change
  stereochemistry (bond order, wedge or hash, topology, element, charge, atom
  positions) now drop those descriptors across the whole fragment, including
  double-bond ``BS`` after atom moves, instead of only on the edited atoms.
- Allow native CDXML saves after deleting a bond from a surviving elemental
  atom by dropping its stale ``BondOrdering`` and ``Geometry``. Keep valid
  ordering on untouched atoms and continue refusing deletions that break
  contracted-node attachment mappings or other native references.
- Refuse alias and ambiguous atom labels (Ac, Ts, Ar) when editing imported
  ChemDraw CDXML in place, matching fresh export; they are no longer written as
  actinium, tennessine or argon. Expand short ``#rgb`` colors such as ``#f00``
  when allocating native palette indices so apply-patch and desktop save no
  longer crash on document-legal colors.
- Keep absolute black in edited native CDXML captions when the document
  foreground is a custom color, instead of rewriting it as index 0 which
  importers remap through ``fgcolor``. Quote native caption ``font-family``
  values in imported HTML so styles (including per-run colors) survive reopen
  when the family is a dot-prefixed system face such as ``.AppleSystemUIFont``.

- Keep imported bare atom labels such as P intact when aligned above or below
  bonds, without adding a hydrogen or clipping the glyph.
- Synchronize atom charges when deleting or replacing imported CDXML charge marks,
  and retain replacement positions on save. Read native symbol centers from the
  correct bounding-box point.
- Keep longer drawing-tool names readable in compact windows by allocating
  button widths from their labels. Separate related tool groups when space
  permits, increase options-bar heading contrast, and use the same teal
  selection cue for option buttons and drawing tools.
- Refresh all six walkthrough GIFs from the current editor, including visual
  subscript controls, figure export preview and supported MOL import/export.
  Capture scripts now isolate recent files and recovery data on macOS as well.
  Keep the first-scheme rings upright with matching side-chain angles and a
  horizontal hydroxyl label in the walkthrough and exported example.
- Match the first-scheme tutorial to visual subscript controls, distinguish the
  CDXML working format from internal schema versions, and correct Windows build
  output paths.

## [0.27.1] - 2026-10-24

### Changed

- Show drawing tool names below icons in equal-width buttons. Keep all tools in
  one compact row that fits the window without overflow controls.
- Move the perspective rotation tool into Select options alongside angle rotation,
  flipping and alignment. Keep its shortcut and checked state.
- Remove the toolbar eraser button; use Backspace to delete the selection.

## [0.27.0] - 2026-10-24

- Remove CDXML from desktop Figure Export; working documents use Save or Save As.
  Remove verbose inline export explanations and show all size limits directly.

### Changed

- Remove editable Chemvas SVG export and reopening. SVG is figure output only;
  use CDXML for editable working documents. Existing files are not modified.
- Confirm replacement when Save As adds a CDXML extension to a name whose final
  destination already exists.

- Preview figures and their output dimensions before export; keep height and
  minimum-font controls displayed directly in the dialog.
- Edit arrow labels with visual subscript and superscript formatting, symbol
  controls and undo/redo. Remove formatting help, example prose and duplicate previews; preserve
  existing document label values when unchanged. Show the character limit only
  as an empty-field placeholder.
- Describe selected molecules, arrows and other layout objects in the status bar.
  Enable alignment for two or more objects and distribution for three or more,
  with explanations when unavailable.

## [0.26.4] - 2026-10-23

### Fixed

- Include preserved native CDXML atom charges in document inspection without
  adding duplicate charge graphics.
- Keep native note bindings aligned when a patch adds notes to external CDXML.

## [0.26.3] - 2026-10-23

### Changed

- Update the release artifact upload and download actions to 7.0.2 and 8.0.2,
  retaining SHA pins and the existing Trusted Publishing workflow.

## [0.26.2] - 2026-10-23

### Changed

- Import native CDXML straight lines, dashed/bold lines, full-head and equilibrium
  arrows as editable Chemvas annotations. Preserve source IDs, stroke metrics,
  arrowhead artwork and reaction references when moving endpoints or recoloring.
  Decorative arcs and unsupported graphics retain their native projections.
- Keep GitHub CI to lint, formatting, type checking, wheel smoke and secret scans.
  Remove Linux test matrices and macOS/Windows workflows; run full platform
  validation locally with `make check`.

## [0.26.1] - 2026-10-22

### Fixed

- Remove hidden native CDXML fallback graphics when their visible object is
  deleted, allowing Save without leaving dangling `SupersededBy` references.
  Remove deleted artwork from reaction arrow and caption lists while retaining
  other reaction metadata and chemical annotation protections.

## [0.26.0] - 2026-10-22

### Changed

- Use CDXML as the sole working-document format for desktop, CLI and browser saves. **Breaking:** retire opening and saving `.chemvas` files without a compatibility reader or automatic conversion. Existing files are left untouched.
- Preserve all new-document editing state in an integrity-bound CDXML snapshot. Native objects remain native where supported; other drawing styles include an embedded visual projection. External editors may retain those styles as images and cannot guarantee Chemvas grouping or settings after editing the native XML.

- Match native CDXML per-bond widths and spacing, and retain caption size,
  baseline alignment, rotation and visibility above graphic backgrounds.
- Preserve filled half-arrow heads, curved equilibrium shafts, and rounded
  dashed frame projections when viewing retained CDXML artwork.
- Retain native CDXML atom font sizes, weight, subscripts, baseline positions,
  right-aligned labels and stacked hydrogens in the editor and figure rendering.

- Preserve embedded CDXML artwork with bounded PNG previews and allow custom
  canvases up to 3000 mm for large native project schemes.

- Open supported single-page CDXML documents, edit them on the canvas, and save
  back through the regular Save/Save As workflow. Preserve native editing state
  across own saves and reject unsupported imports without replacing the canvas.
  Preserve native fragments, reaction references and vector objects through edits;
  document v10 carries the owned XML through saves and recovery.

- Match the font-size popup input height to its Apply button.

- Align image property and canvas dimension fields, and apply the shared input appearance to arrow label editors.

- Align export option rows and use equal numeric field widths in Export Figure and Note Appearance.

- Use consistent thin chevrons and centered button areas for dropdowns, numeric inputs, zoom controls, and toolbar menus, including disabled states.

- Show the selected text size in the toolbar, with point-size entry and a mixed-size indicator.
- Explain which SVG exports can be reopened and how to recover when a plain SVG is opened.

### Added

- Inspect saved note indices and create, move, or replace note content and style
  through hash-bound Graph Patch v1 operations. Rich runs share composition
  validation, and moved notes retain their saved formatting and group references.

### Fixed

- Preserve note selection and native text undo when the font-size popup returns focus on Linux and other Qt backends.

- Keep embedded editing state when only trailing XML whitespace changes, and resolve molecular-area colors through the native color mapping with explicit missing-color errors.

- Check large sparse figures with bounded spatial collision candidates instead
  of rejecting them from the number of all possible object pairs. Dense or
  overly complex geometry still fails without returning a partial report.
- Detect standalone notes crossing arrow strokes, including plain, bold and
  dashed lines, while excluding unpainted glyph holes and dash gaps.

## [0.25.0] - 2026-10-12

### Fixed

- Reuse existing vertices along additional shared edges when fusing benzene rings, preventing hidden duplicate atoms and bonds after deleting an adjacent ring. Refuse ambiguous overlaps without changing the document, including candidates discovered as both fusion paths connect.

- Clear stale valence-warning underlines immediately after atom or bond edits, Undo/Redo and rollback by repainting view-only feedback after committed history changes.

- Preserve live sibling paint order in reviewed CDXML snapshots after Undo, without relaxing overlap or fragment-interleaving checks.
- Keep terminal double-bond labels and inset axes on the same side after fractional translation, save/reopen and Undo/Redo by sharing a translation-stable normal tie rule.
- Reject out-of-range native CDXML RGB channels before eight-bit comparison, returning a clear CLI input error without creating or replacing files.

- Export reviewed CDXML bindings from an immutable saved-document scene, keeping documentary contact IDs correct immediately after deleting bonds and saving. Preserve selection, visibility, group refusals and dirty/stale guards (ADR 0054).

- Add explicit reviewed CDXML label bindings to desktop export, native bold annotations and positioned editable sub/superscript runs. Align vertical/multiple Ar and terminal double-bond labels through common Qt placement (ADR 0053).

- Restore browser movement without Qt, apply the native atom baseline to browser label geometry, and preserve bond centerlines alongside painted outlines for browser selection. Refresh existing joins after ring insertion and through Undo/Redo; rebuild graph indexes before whole-model drawing.

- Require exact measured native palette values during CDXML recovery; edit real XML color elements instead of comment decoys and verify the parsed output palette before writing (ADR 0052).

- Add `review-cdxml` to report native font/style substitutions and palette stability, and create a new palette-restored copy of a known first ChemDraw 25.0.2.14 save without changing authored RGB. Full font and document fidelity remain unresolved (ADR 0051).

- Share facing-glyph anchors for compact labels across screen and headless rendering, serialize explicit label alignment and nearest twentieth-point text sizes (ADR 0048).
- Reject relative paint-order reversals between overlapping straight strokes and opaque filled rectangles while allowing native Z renumbering.

- Preserve native per-line widths for plot lines, arrow segments and TS brackets by emitting unheaded arrows; validate effective arrow paint, endpoints and narrowly linked native fallback IDs (ADR 0047).
- Reject changed inherited or local bond-spacing percentages and newly added spacing overrides in consumer references; native percentage truncation remains a refusal.

- Refresh neighboring bond joins and double insets during partial movement, rotation and history replay; restore stored paint outlines even when rollback redraw fails.
- Distinguish generic-ARY stereo acceptance from concrete-phenyl refusal with active query, endpoint, display and reversed-paint regression checks.

- Apply one centered Bold and native-style double-bond rendering convention to both old and new documents without rewriting their coordinates or source files. Share preview/update/export outlines, retain native bond semantics, correct CDXML double side/spacing, and support single bold_out and double_outer export (ADR 0046).

- Accept native-witnessed hydrogen-count omission forms and definition-fragment ID renumbering without changing source chemistry; retain atom/bond membership and ordered attachment checks (ADR 0045).
- Restrict the seven exceptional TS hydrogen-count forms to their witnessed order-1 bond composition, display and definition context; reject unproven equal-valence alternatives.

- Mark native-verified P/O/H and Me/tBu labels as chemically interpretable; preserve their existing graph and keep genuine native valence warnings visible (ADR 0044).

- Preserve formal charge in native CDXML with explicit charged-atom fragment definitions while retaining visible labels and attached charge marks (ADR 0043).

- Preserve explicitly bound generic aryl as a visible Ar nickname containing an
  ARY query, retaining up to two existing outer connections. Require a typed
  meaning for ambiguous Ar; explicit argon remains Element 18. No source-model
  rewrite or inferred phenyl ring is performed.
- Reject consumer references with changed inherited caption alignment, unproved
  added/removed hydrogen counts, or changed graphic arrowheads.

- Add experimental CDXML consumer-measured note placement with a v2 reference
  binding source, uncorrected producer, label bindings, export options, frames,
  expected fonts and declared consumer environment. Validate text paths and
  molecular objects; retain 1 mm margins after all group moves or refuse.
  Font substitution and native size quantization remain explicit limitations;
  default caption placement is unchanged.
- Preserve full CDXML color-channel precision, preventing native consumer
  truncation of an 8-bit RGB channel when six significant digits were written.

- Export existing native order-1 dotted chemical bonds as CDXML `Order="1"`
  `Display="Dash"`, separately from dashed drawing lines and explicit documentary
  graphics. Refuse bool/float and unsupported dotted orders; keep native v9,
  clipboard and existing tool contracts. Generic Ar attachment limits remain.


The experimental browser editor runs from a source checkout only (`chemvas --ui web`) and is omitted from release distribution packages.

- The first-scheme tutorial draws each side chain as two bonds: ring to a new carbon, then that carbon to the terminal atom. The product doubles only the second bond, matching `examples/first-scheme.chemvas`.

### Removed

- SMILES insertion, Molecule Info, the 3D preview, 3D XYZ export, reaction mapping, and the optional chemistry extra.
- Calculation handoff commands and `machine.json` output, including the project-local observation snapshot. A legacy calculation plan already in a document is still read, and save refuses when that plan would be dropped.
- Abbreviation labels stay as drawn. MOL export does not expand them.

### Changed

- CDXML `aryl_label` (typed API or v2 sidecar) now always emits exported `Ar`
  as a page-level non-chemical caption (`<t InterpretChemically="no">`) with
  author-note and caption metadata `objecttag`s, not as `<n>`, after ChemDraw
  25.0.2.14 was observed to reopen both `NodeType="Unspecified"` and
  `GenericNickname="Ar"` nodes as argon (`Element="18"`). Export refuses when
  Ar still has any non-documentary bond in the document; v1 `generic_aryl`
  paths are unchanged; see ADR 0038 (Proposed).
- CDXML export accepts the unbound group label `Ph` on the wide end (`bond.b`)
  of one order-1 wedge or hash bond whose narrow stereocentre (`bond.a`) is a
  supported pure element, keeping native `B`/`E`, `WedgeBegin`/`WedgedHashBegin`,
  and the existing drawn narrow-end check. Other group labels, `Ph` at the
  narrow end, typed `Ar` bindings, and plain-single rules for `Me`/`tBu` are
  unchanged; see ADR 0035 (Proposed).

### Added

- CDXML label-binding sidecar version `2`: `aryl_label` on drawn `Ar` with an
  explicit `author_note`, plus `documentary_contacts` that permit selected
  native order-1 dotted bonds to export as non-chemical dashed line graphics
  while the `Ar` label stays an unexpanded page caption (not argon, `Ph`, or
  `4-F-Ph` graph). Unlisted order-1 dotted bonds keep chemical encoding; v1 sidecars unchanged.
  Producer encoding only; see ADR 0038 (Proposed).
- CDXML export accepts `CdxmlLabelBinding.aryl_fragment("4-F-Ph")` on a drawn
  `Ar` label with one plain single attachment, emitting a fixed para-fluorophenyl
  nickname graph (`C6H4F`) while keeping display text `Ar`. The identifier is
  bound-only; legends and literal `4-F-Ph` labels are not inferred. Producer
  encoding only; see ADR 0036 (Proposed).
- CDXML export also accepts the same `4-F-Ph` binding on the wide end of one
  order-1 wedge or hash bond when `bond.a` is an unbound supported element,
  reusing the existing stereo `B`/`E`/`Display` encoding; see ADR 0037
  (Proposed). Not verified in ChemDraw.
- File > Export MOL in the browser downloads the selected structure as an MDL
  Molfile through the desktop's selected-only payload and the same V2000 writer
  without expanding abbreviation labels or changing the document.
- View > Valence Checking in the browser underlines the same overvalent atoms as
  the desktop from its shared warning policy, as a view-only switch that is on
  for each opened drawing and never changes, blocks or exports the document.
  It draws only the warnings in view, at most 50,000 zigzag points per view.
- Chemical Copy, Cut and Paste in the browser adapter reuse the desktop's v3
  selection payload (`chemvas-selection`), selection builder, validator and
  paste planning without a parallel schema. Pasting applies atom ID remapping,
  cascade offsets, annotation and group preservation, image budgets and
  perspective reprojection in a single Undo/Redo step. Selections travel as
  system clipboard text where browser permissions allow, falling back to a
  validated copy kept in the current window with an explicit notice. Direct OS
  clipboard exchange between native Qt and web is not implemented.
- Automatic recovery drafts for unsaved browser documents in Qt-free
  `bootstrap/web_drafts.py`, stored in per-user app data or a custom
  `--drafts-dir` folder. An OS process lock restricts folder ownership to a
  single running server, while a concurrent second server runs with recovery
  disabled. Each unsaved document maintains a stable random draft ID with atomic
  complete `.chemvas` payload envelopes, surviving reloads and server restarts
  across port changes. File > Recover Unsaved Work allows explicit recovery or
  discard without multiplying files, requiring confirmation to take over an open
  window. Recovered drawings remain unsaved, and downloading Save does not clear
  dirty state or remove drafts; replacement or undo to a clean baseline removes
  the draft. Up to 16 drafts (96 MiB + 64 KiB each) are retained without age-based
  deletion.
- Documents with images open editable in the browser. Images select, move,
  delete, rotate and flip with their pixels upright, stack in front of or
  behind shapes, align and group as on the desktop. Insert Image places a PNG
  or JPEG the desktop's way and Image Properties edits its box, aspect lock and
  opacity. Image bytes are loaded once per image instead of travelling with
  every edit.
- Grouped documents open editable in the browser. Edit > Group and Ungroup
  (Ctrl+G, Ctrl+Shift+G) follow the desktop's rules, clicking or area-selecting
  a member selects its whole group with the dashed group box, Shift-click
  toggles a group as one unit, and Align and Distribute treat a group as one
  object. Connecting two groups' molecules is refused with the desktop's
  message, and a bond to an ungrouped molecule brings it into the group.
- Perspective documents open editable in the browser. Ring double bonds follow
  the stored 3D view, and moving, rotating, flipping or rescaling the drawing
  keeps the stored depth as the desktop does. The Perspective Rotation tool is
  not in the browser yet.
- The browser Ring page offers the desktop's eight ring templates. The Ring
  tool starts on benzene and places the chosen template free-standing or fused
  to the atom or bond under the pointer, through the same template planning,
  geometry and commit code the desktop uses, with the desktop's grey hover
  preview of where it will go.
- Outward and either double bonds display in the browser, so no bond style
  keeps a document read-only, and right-clicking a double bond offers the
  desktop's Inward, Centered and Outward positions.
- Text notes open editable in the browser. Their saved rich text renders with
  the desktop's document font, line spacing, alignment, paragraph margins,
  sub/superscripts and note box; notes select, move, delete, rotate, flip and
  align with the desktop's rules. The Text tool creates and edits notes in
  place, keeping their formatting, saving once when editing ends and removing
  a note that was emptied. The desktop's Text page steps font sizes and
  toggles bold, italic, superscript, subscript and alignment for the selected
  text, for the text typed next at a caret (a caret format alone changes
  nothing), or for each selected note as one change, and the Color tool recolors
  whole notes with the rest of a selection. Notes with lists or non-point font
  sizes stay read-only.
- Draw and edit all eight bracket kinds in the browser: the Bracket tool
  previews a drag in the desktop's translucent grey and places the default size
  on a click; brackets select, move, delete, rotate, flip and align with the
  desktop's outline bounds, and the Color tool shows the desktop notice instead
  of recoloring them. Strokes and dagger glyphs come from the same path and
  layout code the desktop draws with.
- Shift+T, Shift+G and Shift+E switch to the Bracket, Orbital and Mark tools
  with their default kind in the browser, as on the desktop; the arrow hotkey
  also resets the arrow kind.
- Create and edit all eight orbital types in the browser using the desktop
  lobe geometry, phase colors, movement, rotation and scale rules. Orbital
  edits use the existing document history and `.chemvas` file format.
- Imported charge and radical marks now appear in the browser using native
  attachment coordinates, sizes and label layout. Their hit shapes and selection
  circles now use native geometry and mark/atom priority. The Mark toolbar creates
  all five native kinds; consistent marked documents support editing and explicit
  owner reassignment from the mark context menu, with preview and Undo/Redo.
  Charge shortcuts share native opposite-mark cancellation and collision-free
  compass placement. Mark hover previews and distant-owner guides are not connected yet.
- When all 16 browser sessions are in use, sessions idle for 30 minutes are
  closed to make room, so a crashed tab no longer blocks new windows until the
  server restarts.
- The browser shows a mark's ownership guidance as its tooltip only while the
  owner guide is drawn, as the desktop does; other marks show the owner name.
- Browser bond-length changes now rescale molecular geometry and ring fills about
  the atom center, matching the native command with one-step Undo/Redo.
- Browser grid controls now connect native square/hex geometry, density threshold,
  strengths and arrow/line endpoint snapping without adding document history.
- Browser Canvas Size now shares native paper sizes, orientation and custom
  dimension rules, preserving drawing coordinates with single-command Undo/Redo.
- Browser alignment and equal-gap distribution now use native object grouping
  and rectangle calculations. Partial molecule selections move whole structures;
  original context icons and Edit submenus are connected.
- Browser horizontal and vertical flip now connect the original selection pivot,
  point reflection and annotation transforms, including equilibrium labels and
  arc handedness. Native context icons, menu actions and shortcuts are connected.
- Browser selection frames and rotation knobs now use native eligibility, label
  bounds, screen sizes and drag-angle/Shift rules. Drag previews keep the original
  press state and commit one Undo entry; cancellation leaves the document intact.
  Arrow frame stroke bounds retain small Qt-specific approximation differences.
- Browser plain atom labels and arrow labels now derive document line height
  before small CSS-box rounding, correcting size-dependent vertical offsets.
- Browser Select now connects the native numeric rotation command for atoms,
  bonds, ring fills, arrows, lines and shapes, with the original pivot and
  single-command Undo/Redo. The angle control shares Qt's range and default.
- Browser atom selection uses native label layout bounds and margins rather than
  glyph ink bounds, restoring long-label boxes and the compact-circle threshold.
- Browser shape selection now uses native paths and padding with outlines above
  content.
- Molecular selection now reuses native bond bands, atom indicators and connected
  components. Revision-bound queries and candidate previews supply browser
  outlines; provisional filled atom circles and bond bands are removed.
- Browser arrow/line selection now displays native-width outlines with separate
  head/stem boundaries and a constant screen width, replacing filled bands.
- Unsupported browser area-selection APIs now produce an explicit notice and
  restore the prior selection instead of throwing during a drag. Firefox area
  selection remains unavailable; Shift-click and Select All remain usable.
- Browser presentation adapter selected with `chemvas --ui web`, alongside
  `chemvas --ui qt`. Existing Chemvas services own bond and benzene construction,
  attachment/fusion, deletion, bond styles, atom labels/merging, selected-atom/bond movement and Undo/Redo.
  Shift-click and Select All support multiple selection and single-command deletion. Browser controls reuse
  desktop declarations and artwork; `.chemvas` copies reopen in Qt. Unconnected
  actions remain disabled and unsupported content opens read-only.
  Dotted bonds reuse native dot geometry and double-bond overlay rules. Invalid
  edit coordinates/styles are rejected, and failed initial requests no longer
  consume browser session slots. Context options match the desktop white checked
  boxes; bond gestures reuse native coordinate picking and release-to-bond snapping.
  Atom input follows native hover priority, and label click targets use measured
  ink bounds and compact-label anchor circles from the native predicate.
  Enter/Delete and atom/growth keys also recognize the full label hit shape. Session font measurements now feed
  the native renderer directly; known labels need no second drawing request,
  and previews send edits instead of uploading the document again.
  Glyph measurement excludes faint antialias fringes and stays inside the font
  engine's ink bounds, reducing browser/native label-boundary differences.
  Focused browser controls retain Enter/Space activation while the pointer is
  over the canvas; pointer presses on toolbar buttons preserve canvas focus.
  Arrow and line previews now use the native path calculations for all 19 kinds,
  including equilibrium, circular arcs, quadratic curves, inhibition and wavy lines.
  Unlabelled arrows and lines now use the native move controller and deletion
  planner for selection, dragging, mixed deletion and Undo/Redo. Arrow creation
  now uses the native endpoint snapping, curved control and Shift arc mirroring,
  with desktop arrow options and icons. Line creation, arrow style controls,
  endpoint handles and label editing are connected.
  Selection and eraser now resolve structure targets on the server with native
  priorities and near-bond distance, replacing the fixed browser bond hit stroke.
  Pending selection handles release and cancellation before the response arrives.
  Ring Fill reuses native complete-ring detection and pastel colors. Transparent
  ring interiors support selection, movement, Color and fill-only erasing;
  equal-distance bond hits retain native grid order.
  Empty-canvas drags now select intersecting SVG item shapes, including transparent
  interiors, with additive selection and cancellation of delayed picks. Selection
  creates no history command; later edits reuse existing movement and deletion.
  See [adapter usage and current connections](docs/WEB_ADAPTER.md).

### Fixed

- The browser editor's Bond tool now shows the faint hover preview of the
  bond a click would draw, with the hovered atom or bond ringed, as the
  desktop app does. The preview is transient and never modifies the drawing,
  its undo history, or the recovery draft.
- The browser status bar, window title and new canvas names follow the
  desktop: tool names and hints (including the Ring Fill and chosen-color
  hints), the unsaved marker and file name, and numbered "Canvas N" names.
  Toolbar clicks reset Bond and Mark to their defaults, and the atom label
  prompt no longer carries the context field's length limit.
- Browser Fit to Window, the bond length field and the Text page size limits
  use the desktop's declarations; hover shortcuts and hover delete ignore the
  structure under a mark and take the nearest ring atom inside a ring fill;
  and the hidden-carbon Color notice ignores uncolored orbitals, as on the
  desktop.
- Browser keyboard shortcuts follow the desktop's declarations: Control with
  +, =, -, _ or 0 zooms, F5-F8 act only without modifiers, Alt+arrows turn and
  Shift+arrows move the selection by the desktop's steps, and Control+Y redoes
  where Control is the command key. Control-clicking an unselected object or
  arrow toggles it into the selection instead of replacing the selection.
- Browser context bar pages use the desktop's captions and control spacing.
- Browser arrow sliders widen to a loaded setting beyond their default range
  instead of clamping it, and the arrow label preview uses the interface font
  on the paper surface at the desktop dialog's shared size.
- A new browser canvas continues the active drawing's bond length, sheet,
  arrow, orbital phase and text/note settings, as a new desktop canvas does.
- Documents whose atom charge or radical annotations differ from their marks
  open editable in the browser; as on the desktop, an atom's annotation is
  resynchronized only when its marks change. (The model has no isotopes.)
- Documents with a calculation plan open editable in the browser. An edit
  that breaks the plan's component references leaves the plan out of that
  version with the desktop's save warning, and Undo restores it.

## [0.24.0] - 2026-10-04

### Added

- CDXML export (File > Export Figure, `.cdxml`; CLI `render-document --output
  .cdxml`). Editable ChemDraw XML with native fragments and nodes for pure
  elements, bonds (single, centered double, side-placed ring and chain double
  bonds, triple, wedge and hash bonds with narrow end at begin atom), per-run
  styled text, lines, arrows as grouped line components, and rect/circle
  shapes. Ring records that paint nothing are ignored; visible ring fills and
  unsupported constructs refuse before replacing output. Not verified in
  ChemDraw; see `docs/CDXML_EXPORT.md`.
- Qt-only distribution policy: Built wheel and sdist packages contain the
  standalone Qt desktop application and headless CLI only, excluding
  experimental web adapter modules and assets. Running `chemvas --ui web` from
  an installed package informs the user that the web adapter runs from a
  source checkout.

### Changed

- Rewrite both READMEs around reproducible publication schemes and checked
  script or agent edits, with a six-command script quickstart and a Current
  limits section listing the files Chemvas opens and the inputs it refuses.
  The examples line no longer states a document version the sample files do
  not have.

### Fixed

- Changing bond length now refreshes desktop orbital lobes and visible
  scale/rotate handles, including after Undo/Redo. Their size and positions
  agree with saving and reopening the drawing.
- Undoing an atom charge shortcut (`+`/`-`) or an atom-bound Mark-tool
  addition now restores pre-existing atom annotations, including values
  without drawn marks.
- Fixed macOS Ctrl-click editing before the mark context menu, handle priority
  over marks, and excessive scrolling in the owner-candidate preview.
- Qt borderless rectangle selection no longer acquires interior holes from
  an inherited odd-even fill rule.
- Saving via a case-variant alias of the current path (e.g. `DRAWING.chemvas`
  when the document was opened as `drawing.chemvas`) now triggers the
  external-change SHA guard on case-insensitive volumes instead of skipping
  the external-change warning and overwriting externally modified bytes.
- The desktop status bar names the eraser "Eraser", as its toolbar button
  does, instead of "Delete".
- An inward ring double bond no longer flips outside its benzene ring when
  dotted forming bonds close a second ring through the same edge, as in
  transition-state drawings; the edge keeps the ring made of full bonds. This
  applies to the desktop and the browser, which share the ring index.

## [0.23.0] - 2026-09-28

### Added

- A0–A5, Letter, Legal, Tabloid and custom paper dimensions in Canvas Size and
  document composition, with Undo/Redo and v9 persistence; v7/v8 remain readable.

### Changed

- Share atom position application between movement, transforms and history; use
  document records for shape, bracket and arrow transforms.
- Keep reaction endpoint choices outside widgets and bind calculation errors to
  their results. Consolidate simple Undo recovery and native scene restoration.

### Fixed

- Finalize pasted ring bonds after topology and perspective depth are restored,
  keeping their appearance consistent through movement and Undo/Redo.
- Remove the duplicate Molecule Info menu entry and replace its cube toolbar icon
  with a molecule-and-information symbol.
- Preserve the projected shape of ring double bonds when moving perspective-rotated
  structures, including redraw, Undo/Redo and reopening saved documents.
- Record arrow width and head-size slider drags as one undo step on release.
- Use the benzene insertion planner for previews, including fused bond orders
  and rejected placements.
- Close newly created document windows when loading fails during scene restoration.
- Open Reaction Mapping with Ctrl+Shift+M (Cmd+Shift+M on macOS) or a focused
  toolbar button using the keyboard.
- Show consistent white selection feedback for orbital, text, line and shape
  options, reflecting the active canvas settings and selected text formatting.

## [0.22.0] - 2026-09-28

### Added

- Arrange independently captioned reactants in `1 + 2 → 3` schemes using existing
  plus notes and arrows as explicit connectors in `layout-document`; wrapping
  keeps plus-linked reactants together.

- Record 2D atom correspondence in a right-side Reaction Mapping panel, opened
  from the top-right paired-atoms icon: choose structures,
  map atoms directly on the drawing canvas, review changed bonds, and save mappings
  in `.chemvas` for reaction explanations. Canvas mapping badges only the hovered
  or selected atom pair, with full identities in the panel, and keeps a minimum
  on-screen target for mapping clicks at reduced zoom, including unlabeled skeletal
  carbons. Entering it clears the drawing selection, including selected Notes.
  While it is active, clicks and keys do not edit the drawing or switch tools;
  zoom keys, Tab and menu shortcuts keep working, and Escape exits without
  changing the active drawing tool. A drawing that cannot be loaded shows a repair
  page naming the atom or alias to correct. Return and Escape keep the panel draft;
  only Save mapping to document records the mapping, and the saved pair stays
  selected. Optional geometry export can check expanded atoms in a cancellable
  worker that keeps running when the window is minimized, the panel is hidden or a
  window close is cancelled, then export a new handoff folder; a check that fails
  to launch unlocks the panel. Charge, multiplicity or mapping edits invalidate
  the check and researcher confirmation. Canvas edits and document switches also
  invalidate the panel snapshot. The folder includes the exact checked document,
  initial XYZ structures and the `machine.json` the check wrote, written last so
  that a folder without it is incomplete; separate components still require
  external placement and endpoint optimization.

### Removed

- Remove the desktop Arrange Scheme dialog and menu entry. Automated layout
  remains available through `layout-document`; existing drawings and manual
  alignment, distribution and grouping remain supported.

- Retire precomplex geometry/profile validation. The v2 document reader preserves
  historical endpoint archives as opaque JSON and refuses a document whose archive
  holds a number beyond the floating-point range; calculation export never
  consumes them. No-op saves and edits to other pairs keep archives as written.
  Editing a pair clears its archived placement as before, and repairing the
  charge of a shared state clears the archives of the pairs that use it. No
  precomplex generation or selection interface remains.
- Remove the modal **Calculation ▸ Edit States and Steps...** dialog; the Reaction
  Mapping panel replaces it.
- Remove the bond geometry helpers `scale_segment`, `extend_segment` and
  `bold_out_scale`, with their `DEFAULT_BOLD_OUT_LENGTH_SCALE` default, from
  `chemvas.features.rendering.bond_geometry` and the three functions'
  re-exports from `chemvas.features.rendering`. Nothing in the repository
  called them.

### Fixed

- Keep Undo recovery snapshots bound to their original restore and release
  callbacks, even when command execution changes the operation hooks.
- Reduce repeated document snapshot collection during small edits and paste
  operations while preserving exact Undo and Redo.
- Preserve the previous recoverable autosave when a new snapshot exceeds the
  document size limit, and report the failed autosave instead of publishing an
  unreadable replacement.
- Keep the Reaction Mapping save action visible while its tabs scroll, and use
  its toolbar icon as the entry point instead of a separate menu-bar dropdown.
- Add a keyboard-accessible recovery action beside persistent recovery notices.
- Display flip shortcut hints using the native modifier names on each platform.
- Reuse bounded hashes of immutable embedded image strings during dirty checks
  and autosave. Fresh document collection, live Note edits, strict write validation
  and saved-file checksums remain unchanged.
- Permit structural correspondence across ring formation/opening. Ring-changing
  matches that the drawing's symmetry does not relate request explicit atom
  mappings instead of selecting an arbitrary embedding; matches that a symmetry
  of both endpoints relates, keeping drawn labels, charges, radicals, bond orders
  and existing mappings, count as one correspondence, and reviewed anchors remain
  mandatory constraints. Steps that keep their rings still suggest symmetric
  catalysts, ligands and aryl groups, such as Schreiner thiourea, Pd(PPh3)n or
  triarylmethyl groups, drawn apart or bonded into an intermediate, without
  reaching the candidate limit, and existing atom mappings narrow the search. A
  ring-changing step on such a structure, such as a 5-exo cyclisation on
  Pd(PPh3)3, is suggested with only its reacting atoms mapped or with none;
  mappings scattered over symmetric ligands can still reach the candidate limit.
  A mapping that no correspondence can hold is refused as misaligned when the
  bounded review can rule it out, instead of at the candidate limit.
- Draw the boat template with two raised ends and a folded outline. It fuses on
  its flat bottom edge, so no atom folds across an existing ring, and the inner
  line of a double bond on any edge stays inside the ring. Bond lengths in this
  perspective depiction are projected, not equal 2D metric lengths.
- Fit ordinary free Notes to painted glyphs, backgrounds and text decorations.
  Native lists, nested frames and color/bitmap fonts retain conservative layout
  bounds so their additional paint is not clipped.
- Keep temporary save, export and error feedback readable beside compact recovery
  and autosave notices, with full notice text available on hover. A paused
  autosave or Quit and a recovery cleanup failure are painted first and keep a
  readable width; the context labels give way only as far as a notice needs.
- Keep autosave and Quit working when recovered originals cannot be removed. The
  status notice reports the paused cleanup, and later autosaves retry it. A
  session whose only leftover is the staging file of a write interrupted by a
  crash is removed.
- Keep autosaving every other document when one document with unsaved changes has
  a snapshot that would omit data, such as a Calculation Plan left stale by a bond
  edit. Autosave skips only that document: its last autosaved copy stays in
  recovery, and the status bar names the document and the reason until a later
  autosave saves it; edits made to it in the meantime are not recoverable. A
  document saved in that state is recorded as saved. Previously such a document
  paused autosave for every window.
- Release recovered drawings one at a time, so a later launch no longer offers
  drawings already recovered from a session that also holds an unreadable
  snapshot or an unrecognized file; those stay with their warning.
- Give a recovered untitled drawing a name no open document uses, so recovering
  beside a new window no longer produces two windows with the same title.
- Close the window opened for a recovered drawing that fails to open, so retrying
  a partial recovery leaves no blank windows.
- **File → Recover Unsaved Work…** no longer removes cleanly exited sessions of
  running Chemvas processes; startup cleanup retires them once their process is
  gone.
- Show platform-native zoom shortcuts and retain reset/exact-zoom instructions
  when the zoom percentage changes.
- Render arrow-label previews on a readable paper background in dark system themes.
- Roll back a failed atom-label edit completely, including any atom merge and
  bond retargeting, instead of leaving a half-applied label without an Undo entry.
  This covers label shortcuts, the Enter prompt, the Text tool and Delete on a
  bonded label.
- Allow the Options toolbar to expand so hidden SMILES controls can be used in
  narrow windows.
- Select a Note visibly, with its selection box, when the Perspective tool is
  clicked on it. The Note was previously selected without any indication, and
  Delete still removed it.
- Carry a curved arrow's bulge with its chord while an endpoint is dragged: the
  curve turns and scales about the fixed end, so asymmetric curves keep their
  shape, and an end returned to its original position leaves the arrow and the
  Undo history unchanged, including an arrow shorter than the minimum drag length.
- Restore the selection with one redraw when a Perspective rotation ends or is
  cancelled.
- Keep atom-mapping status columns readable after refreshing or clearing mappings.
- Name the actual problem when a calculation plan cannot be saved. A plan whose
  own data is invalid now shows the validation message and points to reopening a
  saved copy or `chemvas attach-plan`, instead of advising to undo a structure
  change, and the Reaction Mapping panel names the saved plan, not the drawing.
- Remember accepted figure-export options within the window, including size and
  readability limits, so failed exports can be corrected and retried.
- Keep a window and its unsaved drawing open when an error interrupts closing it,
  and report the error in that window's status bar, even when another window is
  active. Such a window previously closed without
  asking to save, and autosave and later saves then failed for the other windows.
  A close or Quit that stops partway can be repeated.

## [0.21.0] - 2026-09-25

### Changed

- Recover interrupted work explicitly with **File → Recover Unsaved Work…**.
  Drawings open as unsaved copies; recovery sources are removed only after the
  copies have been autosaved. Startup stays empty, and a completed clean exit
  removes snapshots of discarded work. Recovery, autosave and Quit notices no
  longer erase one another.
- Remove the unused last SMILES input from canvas state and Undo commands.
  Existing v7/v8 files remain readable; new saves write the compatibility field
  as `null` without changing the original file on open.
- Bold clicks and drags over existing bonds now share the same rules, preserving
  bond order and double-bond alignment. Crossed unspecified double bonds still
  reject this display edit.
- Selection writes, ID restoration and Select All now belong to the selection
  controller. Selecting a connected structure publishes its completed selection
  once instead of redrawing after each item.
- Desktop and CLI document creation share validation and number normalization.
  Graph patches pass their validated payload to the CLI without rebuilding it;
  existing document bytes and validation messages are preserved.

### Fixed

- Deselecting arrows and shapes clears their edit handles, preventing subsequent
  drags from editing deselected objects through stale handles.
- Canvas mouse moves update insertion previews and hover highlighting once,
  through the guarded mouse-event path.
- All CLI document writers enforce the document byte limit before publishing.
  Oversized patch candidates, including dry runs, and calculation-plan inputs
  are rejected without writing an output file.
- Bond style and direction edits restore the document, selection, and history
  when rebuilding bond graphics fails.
- Undoing and redoing bond deletion refreshes neighboring double-bond placement
  and bold-bond joins, matching a freshly opened document.
- The double-bond context menu cancels an active drag before applying an edit,
  so a delayed mouse release cannot overwrite the chosen style.
- Showing curved-arrow handles preserves the document's control points. Endpoint
  dragging owns curve adjustment, so selecting an arrow no longer changes it.
- Perspective rotation refreshes atom hit testing during preview, commit, and
  cancellation, preventing duplicate atoms at rotated positions.
- Bond-length changes on empty or annotation-only canvases now update the dirty
  state and can be undone and redone.
- Unhandled Python slot errors in the desktop app are logged and reported in the
  status bar instead of aborting the Qt event loop.

## [0.20.0] - 2026-09-25

### Changed

The entries below are internal and change nothing a user or a document can
observe.

- State writes that coordinate fields or coerce values are owner methods
  again: `CanvasDocumentMetadataState.set_display_name` / `set_source_sha256`
  / `invalidate_note_chrome`, `SceneClipboardState.record_paste_source`
  (both fields, one call), `SelectionState.add_selected_note` /
  `remove_selected_note` / `clear_selected_notes`,
  `SelectionInfoState.touch_interaction` and
  `CanvasCallbackState.set_window_callbacks`. The direct field assignments
  ADR 0014 had inlined at those sites, and the three canvas-level helper
  functions, are gone ([ADR 0016](docs/adr/0016-typed-window-boundary-and-state-owners.md)).
- The main window boundary is typed again. `chemvas.shell.main_window.MainWindow`
  is generic in the runtime classes bootstrap supplies, `chemvas.ui.window.main_window_like`
  binds them once as `MainWindowLike`, and every `window` parameter in `ui`
  is annotated with it; `services`, `runtime_state` and `tab_references`
  are no longer `Any`. `status_bar_for(window)` narrows the optional status
  bar in one place ([ADR 0016](docs/adr/0016-typed-window-boundary-and-state-owners.md)).
- Duplicated function bodies have one home: `validate_source_document` and
  `sha256_hex` in `bootstrap.document_cli_shared` replace three copies each;
  `preview_scene_renderer.clear_scene_items` returns the empty pool and
  replaces `clear_smiles_preview`, `clear_bond_preview_items` and
  `clear_handle_items`; `PreviewDragTool.snap_start_point` replaces two
  identical `on_mouse_press` overrides; the ring-fill factory, the curved
  handle helpers, the bond-width wrappers, the preview colour and the model
  property wrappers on the build service and scene controllers are read from
  their owners ([ADR 0015](docs/adr/0015-owners-and-qt-free-features.md)).
- Scene-item collections have one owner. The sixteen `canvas_scene_items_state`
  functions (`ring_items_for(canvas)`, `append_scene_item_for`,
  `scene_item_collection_for`, ...) become `SceneRenderState` methods, read as
  `canvas.runtime_state.ring_items()`, `.append_scene_item(name, item)` and so
  on; the module keeps the projection dataclass, its two collection tables and
  `require_scene_record_id`. The test double in `tests/runtime_state.py` is a
  real drawing state with the editor-only fields defaulted
  ([ADR 0015](docs/adr/0015-owners-and-qt-free-features.md)).
- Model access has one owner. The eighteen `canvas_model_access` helpers
  (`atom_for_id(canvas, id)`, `bond_for_id`, `set_bond_for_id`,
  `trim_bonds_direct_for`, the atom-annotation helpers, ...) become
  `MoleculeModel` methods, `canvas.model.atom_for_id(id)` and so on, and the
  module is removed; the ring-polygon rescale stays in the geometry controller
  and the mark-driven annotation sync in the mark scene service. Tests that
  faked the model with a namespace use a real `MoleculeModel`
  ([ADR 0015](docs/adr/0015-owners-and-qt-free-features.md)).
- `features` is Qt-free. The eleven modules that imported PyQt6 (selection
  centre, handles and outline paths; export painting, raster, scope, vector
  and the render service; insertion ring occupancy and structure growth
  geometry; shape geometry) move to the `ui` package that uses them, the
  feature packages stop re-exporting them, and `test_package_dependencies`
  asserts the whole layer, not only `features.hover`, imports neither PyQt6
  nor the adapters ([ADR 0015](docs/adr/0015-owners-and-qt-free-features.md)).
- One spelling per canvas- and window-owned value: 130 single-statement
  forwarders such as `atom_items_for(canvas)`, `services_for_window(window)`
  and `remove_marks_for_atom_for(canvas, atom_id)` are inlined at their call
  sites and removed; callers read `canvas.runtime_state.<state>.<field>`,
  `window.<attribute>` or call the owning service directly
  ([ADR 0014](docs/adr/0014-one-spelling-for-canvas-and-window-state.md)).
  Tests patch the owner instead of the removed seam. The `*_for_window`
  operations with logic stay in `main_window_ports`.

The entries below are internal and change nothing a user or a document can
observe, except one behavioral unification noted first.

- The context bar's rotate, flip, align, distribute and bond-length controls
  now run the same window operations as the Edit menu, so they cancel an
  active pointer gesture before transforming the selection and do nothing
  when no canvas is active. Previously the context bar used a second copy of
  those operations that skipped both.
- Architecture tests assert contracts, not inventories: 178 tests that pinned
  removed module names, forwarding routes or bundle assembly are gone
  (`test_architecture_boundaries.py` 6,159 → 2,829 lines), and the
  `REMOVED_COMPATIBILITY_MODULES` list with them ([ADR 0012](docs/adr/0012-flat-editor-runtime-and-ui-packages.md)).
- `CanvasRuntimeServices` is flat. The eight `*ServiceBundle` dataclasses and
  their builder modules are removed; `chemvas.ui.canvas.canvas_services`
  constructs every runtime directly. Tests build partial runtimes with flat
  keyword arguments.
- One spelling per canvas collaborator. Twenty-two forwarder modules
  (`canvas_service_ports`, `canvas_service_access`, `renderer_style_access`,
  `rdkit_adapter_access`, `scene_render_access`, the `*_state_for` accessors
  and others) are removed; callers read `canvas.services.<name>`,
  `canvas.runtime_state.<name>`, `canvas.renderer`, `canvas.rdkit`,
  `canvas.render_context` and `canvas.model` directly, and `CanvasView`
  declares those attributes.
- No upward package edges. The `Molecule3D*`, `MoleculeIdentifiers` and
  `RDKitResult` value types move to `chemvas.domain.chemistry_types`, so
  `core` no longer imports `features`; the window registry state moves to
  `chemvas.shell.window_registry`, and `SessionRecoveryService` receives its
  window opener from bootstrap, so `ui` no longer imports `bootstrap`.
- `MainWindow` exposes `services` and `preview_3d`; the window ports read them
  instead of private fields.
- Seven modules over 1,000 lines are split along responsibility seams with no
  behavior change ([ADR 0013](docs/adr/0013-editor-followups-splits-ports-core-scope.md)):
  the document schema, value predicates and validation leave
  `domain/document/state.py`; concrete model commands leave `core/history.py`
  and opt into exact-transaction handling by class flag; scene runtime restore,
  the delete tool's session, note rollback snapshots, the calculation dialog's
  widgets and window entry point, and the RDKit helper's alias-fragment,
  correspondence, embedding and stereo concerns each get their own module.
- Window services import `main_window_ports` directly instead of receiving
  forty `*_for_window` callbacks from bootstrap; only cross-service
  collaborators and two late-bound callbacks are injected.
- Tool logic modules move from `core` to `ui/tools`, and template geometry to
  `ui/molecule`; `core` is the Qt-free engine tier (history, RDKit backend,
  molfile and SVG round-trips, document I/O).
- `chemvas.ui` is grouped into subpackages by responsibility: `canvas`,
  `scene`, `window`, `tools`, `selection`, `molecule`, `insert`, `history`,
  `export`, `dialogs`, `session` and `preview3d`, beside the existing
  `annotations` and `transactions`. Files moved without behavior changes;
  import paths gained the package segment.

## [0.19.0] - 2026-09-24

### Added

- A dockable Molecule Info inspector with 3D rotation/zoom, XYZ export,
  hydrogen-inclusive atom counts and independent ring counts.
- View-only bond angle guides and conservative, optional valence warnings for
  common H/B/C/N/O/F charge states; document data and figure exports are unchanged.
- A status-bar None/Hex/Square grid control with 15%, 20% and 25% strength.

### Changed

- Store shapes, arrows, brackets, images, orbitals, ring fills, notes and marks
  as ordered document values independent of their Qt graphics items.
- Store groups and Undo/Redo commands as document IDs and values, recreating
  collected graphics when replay needs them while retaining selection and order.
- Share annotation creation and rendering across the editor and headless exports,
  consolidate movement ownership and remove redundant forwarding modules.
- Replace mandatory accessor/service layering rules with responsibility-based
  boundaries, and update English and Korean architecture guides.

- Streamline documentation across English and Korean guides to focus on clear,
  action-oriented instructions and remove redundant disclaimers.
- Reflect toolbar tool changes once, including bond-style choices, through one
  owner of checked actions, status hints and tool options.
- Keep Molecule Info and its 3D preview when the selected structure is only
  translated; relative geometry and electronic annotations still invalidate it.
- Reuse valence warning results across repaints and coordinate-only edits while
  checking chemical values to keep direct edits, Undo and recovery accurate.
- Group the drawing toolbar into five sections, use teal checked icons and
  segmented options, and reduce toolbar/tab padding while keeping button sizes.
- Keep one shared SMILES field beside the active tool options, with Enter or
  Insert starting placement. Actual menu buttons carry a small corner indicator.

### Fixed

- Keep annotation data and group references in saved documents when their
  graphics items are detached, destroyed or recreated.
- Preserve paste selection and stacking among annotations, atom labels and bonds
  through Undo/Redo after graphics collection.
- Restore weak projection caches after failed history replay so a subsequent
  retry uses valid records; prevent old graphics cleanup from deleting a replacement.
- Restore every annotation collection and its history when document replacement
  fails; remove partial document registrations when structure cleanup also fails.

- Reapplying a note's existing color preserves Redo, including notes restored
  with leading or trailing whitespace. Pending typing and color now share one
  history action and the document's transaction rollback.
- Typing in a note updates the unsaved marker without serializing embedded
  images on every keystroke. Saving, closing and recovery retain exact full
  document comparisons.
- Deferred Ring Fill presets are cancelled when the active canvas changes or
  the window is destroyed, preventing a swatch from changing another document.
- Deferred Color and Ring Fill presets stop during application Quit confirmation
  and shutdown, protecting already-confirmed documents while another window's
  save prompt processes events. New presets work normally if Quit is cancelled.

## [0.18.0] - 2026-09-22

### Added

- Color and Ring Fill offer 16 preset colors and a More colors picker for
  arbitrary custom colors.

- Bring to Front and Send to Back for selected images and shapes in the Edit
  menu, with saved stacking order and undo/redo support.
- Text rotation through the existing selection Rotate controls. The angle is
  retained in documents, clipboard content, history and figure exports.

### Changed

- Composition v2 requests support note rotation and image/shape stacking; v1
  remains supported with its original strict fields.

- New clipboard selections use v3 for rotation and stacking; valid legacy v2
  selections remain pasteable, with strict validation of their original fields.

- New saves use document format v8, schema 1, for text rotation and image/shape
  stacking. Supported v7 files remain readable; v8 requires Chemvas 0.18.0 or
  later. Keep the original v7 file when sharing with older installations.

### Fixed

- Desktop launches start blank or open only the explicitly requested document.
  Previous documents are no longer reopened automatically; existing crash
  snapshots remain available on disk for manual recovery. Completed clean-session
  metadata without recovery payloads is cleaned up after its process exits.
- Selecting a shape once exposes its corner and edge resize handles.

- Opening the editor no longer loads Calculation operations before they are
  requested. Existing saved plans remain part of the document compatibility
  contract independently of Calculation support.

- Generic `OR`/`RO` labels align bonds to oxygen. Compact `tBu`, `t-Bu` and
  `i-Pr` labels retain their spelling and align their facing end on diagonal
  attachments instead of centering the whole label on the bond.

- Rings composed directly from atoms and bonds keep double bonds inside the
  ring without requiring a separate ring-fill object, including after closing
  or opening a cycle.
- Bonds clear the complete atom-label silhouette, so vertical connections to
  labels such as `Ph` do not enter the gaps between their letters.

- Unicode subscript digits in Atom labels, such as `PPh₃`, use ordinary digit
  glyphs with a single subscript size and baseline adjustment on the canvas and
  in exported figures. They no longer shrink and drop a second time; the stored
  label text is preserved.

## [0.17.1] - 2026-09-21

### Fixed

- Rejected keyboard nudges of shapes and TS brackets report an interaction error
  instead of terminating Qt. The failed edit preserves the document and its
  undo/redo stacks, and subsequent valid edits remain usable.
- SMILES insertion retains explicit carbon labels present in its converted
  model, matching the label shown by the preview.
- Shape and TS bracket records are released when their detached graphics items
  are no longer held by history or recovery, instead of accumulating until a
  new document is opened. Items still needed by undo and redo retain their
  records. Adding either kind no longer copies the entire record store for
  failure cleanup.
- Failed edits restore dagger and double-dagger construction glyphs along with
  their paths, so the minimum-font check remains usable after rollback.

### Changed

- SMILES insertion previews draw directly into a temporary scene using the
  shared molecular and annotation renderers. The throwaway editor, document
  replacement loader and preview-only undo builder are removed; actual
  insertion remains undoable.
- GUI and command-line figure export share an explicit scene rendering context.
  `render-document` and `check-layout` build a scene without constructing the
  canvas editor or its history and input services. Document formats and output
  sizing contracts are unchanged.

## [0.17.0] - 2026-09-18

### Added

- `chemvas.domain.document.TSBracket`, a Qt-free record of a transition-state
  bracket, with `ts_bracket_from_state`, `ts_bracket_to_state` and
  `normalized_ts_bracket` (an ordered rectangle with the edges it was given)
  over the existing document schema. Each canvas keeps one record per bracket
  item; every edit and every rollback path keeps it current, and saving, undo
  and drawing read the record (see Changed). The file format is unchanged, and
  0.16.0 opens a document saved by this release.

### Changed

- TS brackets are saved, undone and moved as document data instead of being
  read back from their graphics items. A saved bracket now carries the values
  the document states, however its corners were given: an ordered rectangle
  running from 78.95 to 208.83 keeps 208.83 where Qt's read-back wrote
  208.82999999999998, and one whose corners arrive swapped keeps 10.2 where it
  wrote 10.199999999999989. Moving a bracket is arithmetic on its coordinates.
  As before, a file from another tool gets an ordered rectangle on open and is
  stable after that, and a file Chemvas already saved re-saves unchanged;
  unlike before, no edge moves on the way. A bracket drawn with the bracket
  tool still takes the rectangle Qt computes from the drag.
- Moving a TS bracket redraws it from the document's current bond settings
  instead of shifting the drawing it already had, which is what a flip or an
  undo already did. A dagger drawn before the bond length was changed is
  therefore redrawn at its new size the first time it is moved, rather than the
  first time it is flipped.
- A move that would take a TS bracket past the largest number a document may
  hold is refused instead of moving it there and leaving a document that cannot
  be saved, which is what 0.16.0 did. A mouse drag reports that the interaction
  could not be completed; the same refusal during a keyboard nudge ends the
  session, as it already did for a shape.

### Fixed

- A dagger or double dagger keeps the size of its glyph while the bond length
  is unchanged. A box 25 units tall asks for a glyph exactly between two pixel
  sizes, and after a move the stored height could be one floating-point step
  short of 25, so the glyph came back a pixel smaller the next time the bracket
  was drawn from that height: at once on a flip or an undo, and again when the
  document was reopened. The size is now computed with that noise rounded away.
  A dagger is still sized against the bond length, so lowering the bond length
  and then moving one still redraws it smaller (see Changed).
- Record ids are never handed out twice. Nothing in the desktop app or the
  CLI reaches this today: it needs `load_model` on a canvas that holds shapes,
  and only the SMILES preview calls that, on a throw-away canvas. There, a
  shape could be saved as a different shape after an undo failed part-way.
  Undoing a structure load re-creates the shapes it removed; when a later part
  of that undo failed, the rollback also rewound the counter that numbers shape
  records while history kept the re-created item, so the next shape drawn took
  the same number and the older item came back carrying the newer shape's
  values. Record ids now come from a counter no rollback touches. After such
  a failed undo, undoing that load (and so the steps before it) stays refused
  with an error for the rest of the session instead of restoring a shape with
  the wrong values; the document, redo and further editing are unaffected.

### Removed

- `chemvas.features.annotations.BRACKET_KIND_VALUES`, a second copy of the
  bracket kinds a document may hold. `VALID_TS_BRACKET_KINDS` in
  `chemvas.domain.document.state` is the one definition; the bracket menu is
  checked against it.
- The `next_shape_id` field of `chemvas.ui.canvas_shape_state.CanvasShapeState`.
  Scene record ids now come from
  `chemvas.ui.scene_record_ids.new_scene_record_id`, a process-wide counter that
  no rollback touches, so the store no longer carries one (see Fixed).

## [0.16.0] - 2026-09-17

**Compatibility.** `pack-step` now writes `chemistry/elementary-step` v2:
`endpoint_pair` is gone for every step, single-component ones included, and
validating the artifact needs `machine-contracts` v1.1.0 or later. The three
precomplex commands are removed; precomplex data already stored in a document
is kept but no longer used. Graph Patch `remove_bond` now deletes the atoms it
leaves bare, so a v1 patch that referred to such an atom afterwards is
rejected. Details are under Changed and Removed.

### Added

- `chemvas.domain.document.Shape`, a Qt-free record of a free decorative
  shape, with `shape_from_state`, `shape_to_state` and `normalized_shape` over
  the existing document schema. Each canvas keeps one record per shape item;
  every edit path and every rollback path keeps it current, and saving, undo
  and drawing read the record (see Changed). The file format is unchanged.

### Changed

- `pack-step` now writes payload `chemistry/elementary-step` v2, which requires
  `machine-contracts` v1.1.0 or later to validate. `endpoint_pair` is replaced by
  `endpoint_geometry`: each included component is embedded separately by RDKit
  and published with its role, Chemvas atom IDs, canonical `atom_indices`,
  formal charge, radical and electron counts, and exact XYZ. The bond changes
  repeated under `reaction_center` carry the atom indices of their two atoms.
  No relative placement of components
  is provided, and per-component multiplicity is not inferred. Operation IDs use
  a new digest, so artifacts from this version never share an ID with v1
  artifacts for the same step.
- Hand off multicomponent elementary steps without a precomplex. A drawing does
  not determine how separate molecules sit against each other, so `pack-step`
  no longer requires generated or reviewed placements. A step is ready once its
  source mapping is complete and both endpoints share charge and multiplicity,
  whatever the number of included components.
- Graph Patch and whole-document Save or Export no longer check reviewed
  precomplex pairs. The "Calculation Plan Needs Attention" prompt now appears
  only for an invalid or stale plan.
- Graph Patch `remove_bond` now removes an endpoint the removal leaves with
  no bond, no label and no mark, with its perspective coordinate and group
  membership, and drops any ring fill that no longer forms a bonded cycle,
  using the same rules as deleting the bond in the desktop editor. Before,
  the patch kept such an atom as an invisible implicit carbon. The operation
  report gains `removed_atom_ids` and `removed_ring_fill_count`, and
  `inspect-document` advertises `remove_bond_removes_bare_atoms`. This changes
  the result of existing v1 patches: a later operation in the same patch that
  refers to the removed atom now fails with "atom N does not exist", so add
  the new bond before removing the old one, and a patch is rejected if a
  Calculation Plan still references a removed atom.
- Shapes are saved, undone and edited as document data instead of being read
  back from their graphics items. A saved shape now carries the values the
  document states: an opacity of 0.25 is written as 0.25 (Qt's read-back used
  to write 0.2500038146972656), an edge no longer drifts by a floating-point
  unit on save, and moving a shape is arithmetic on its coordinates. As
  before, a file from another tool is made canonical on open (ordered
  rectangle, lowercase six-digit fill with an explicit opacity) and is stable
  after that; a file Chemvas already saved re-saves unchanged. The file
  format is the same, and 0.15.0 opens files saved by this version.
- Stack hydride labels tightly. When the hydrogens of an `OH`, `NH2` or
  `CH3` label sit on their own line above or below the element, that line
  now starts a quarter of a capital height from the element's ink instead
  of a full font box away, so the two lines read as one label. A
  subscript in the upper line keeps its own clearance.
- Decide what a bond removal takes with it in one place. The atoms it leaves
  bare and the ring fills it breaks are now computed by Qt-free rules in
  `chemvas.domain.document` (`orphaned_atom_ids`, `broken_ring_fill_indices`,
  `ring_fill_is_intact`, with `bond_endpoint_ids` and `atom_shows_itself`),
  and the single-bond, selection and eraser delete paths all call them instead
  of each keeping its own copy. Desktop delete behaviour is unchanged; Graph
  Patch `remove_bond` uses the same rules (above).
- Move the Calculation Plan consistency rules (declared charge versus
  component charges, matching element labels across a mapping) and the
  RDKit conversion records (`AtomMapEntry`, `CalculationArtifacts`) into
  `chemvas.domain.document`, which also exports `validate_calculation_plan`
  and `validated_plan_and_inventory`. Saving, Graph Patch and the RDKit
  adapter no longer import the calculation feature; a dependency test keeps
  it that way. `chemvas.features.calculation_bundle` still exports the same
  names.
- State in `docs/DOCUMENT_COMPATIBILITY.md` that calculation data carried by a
  document is preserved with or without the RDKit backend, and which facts
  (component membership, mapped atoms, declared charges, mapped-atom labels)
  validation, the save prompt and `inspect-plan` check when a plan no longer
  fits its drawing; none of them discards data on its own, and other edits
  pass unnoticed.
- Document the shared bond-removal rules in `docs/ARCHITECTURE.md` next to
  the shared atom-move semantics, in English and Korean.
- State in `docs/DOCUMENT_COMPATIBILITY.md` how the next document format
  will let a file say which reader it needs: v8 adds a `schema` revision and
  a `min_reader` release to the wrapper, readers judge support by revision
  and name the release that can open a newer file, and v7 stays frozen
  without a revision number. Policy only; no format change ships here.

The remaining entries are internal and change nothing a user or a document
can observe.

- A shape's graphics item carries only its kind and a runtime id. The
  rectangle, kind and stroke it used to mirror are gone, the item-side state
  reader is removed, a shape drawn with the tool gets its record from how it was
  drawn, and an item without a record cannot be attached. Architecture tests
  keep shape outlines to the two modules that paint them.
- The main-window ports no longer resolve the canvas service container. Each
  window getter composes the active canvas with a canvas service port and
  returns the concrete type; five ports the window side needed are added to
  `canvas_service_ports`, and `main_window_ports` leaves the resolver
  exemption list, so the container layout is named in one module.
- The canvas service ports return the concrete service types instead of
  `Any`, and four alias ports that resolved a path another port already
  named are removed (`structure_insert_build_service_for_access`,
  `structure_mutation_build_service`, `history_atom_mutation_service_for`,
  `history_bond_mutation_service_for`). An architecture test keeps one name
  per container path in that module, rejects aliases written as delegating
  functions or module-level assignments, and requires every return type to be
  a concrete class. The four access wrappers that pass a port's result on and
  `CanvasHistoryService.operations` carry the type too.
- Canvas input events travel one hop less. `CanvasView`'s event overrides ask
  the view port for the input or pointer controller and call it, keeping the
  fallback to Qt while services are not attached yet and the exception
  containment around mouse handlers; `canvas_view_event_router`, which only
  forwarded, is removed, and its two scene-selection callbacks live beside
  the callback state. Hit testing receives the view's `viewportTransform` by
  injection.
- `CanvasRuntimeServices` names the concrete type of all fourteen fields
  instead of declaring thirteen of them `Any`. The architecture rule that
  forced the `Any` — no cycle through the history/transaction cluster, even
  an annotation-only one — now counts eager and lazy imports and leaves
  `TYPE_CHECKING` edges out; runtime cycles stay forbidden, and core history
  still may not import the UI in any form. `build_canvas_services` carries
  the container's type through instead of `Any`, and `Tool.canvas` is
  annotated explicitly because mypy resolves the new annotation-only cycle as
  one unit.
- `DocumentSavepoint` no longer snapshots `pushed_commands`, an attribute only
  lightweight test canvases have. Recovery covers the state the product owns,
  as ADR 0002 decided; no test relied on the capture.
- Services and controllers reach the canvas through access functions
  (`chemvas.ui.canvas_viewport_access` is new) for viewport rect, transform
  and pan capture and restore in the document session service, scene and
  model lookups, and the frame style set when a tab creates a canvas. An
  architecture test bans attribute reads on the names `canvas` and
  `self.canvas` in `ui/*_service.py` and `ui/*_controller.py`;
  `docs/ARCHITECTURE.md` describes the rule.

### Fixed

- Remove a carbon whose last bond is deleted after its explicit `C` label
  was hidden. Hiding the label left the atom flagged as labelled, so orphan
  cleanup kept an invisible atom that Delete could not remove and that
  reappeared as `C` on reopening. A hidden carbon is now implicit.
- Delete over a hovered labelled atom without bonds removes the atom.
  Stripping the label there produced an invisible carbon instead; bonded
  atoms keep the label-first behaviour.

### Removed

- The `generate-precomplex`, `inspect-precomplex` and `select-precomplex`
  commands and the `chemvas.features.precomplex_generation` package
  (rigid-placement candidate generation), reviewed-pair validation, the
  `multicomponent_precomplex_*` and
  `precomplex_endpoint_topology_not_supported` blocking reasons, and the
  handoff codes `chemvas/precomplex_contact_graph_incomplete`,
  `chemvas/precomplex_no_candidates_survived` and
  `chemvas/precomplex_unsupported_radius`. The Python
  exports `precomplex_basis_sha256`, `validate_reviewed_precomplex_pair` and
  `validate_reviewed_precomplex_pairs` are gone, as are the
  `CalculationStepPreparation` methods of the first two names, and
  `path_precheck` no longer accepts `document_state`. Documents that already
  store precomplex candidates or reviews still open, and saving keeps that
  data unchanged, but calculation handoff ignores it. As before, editing a
  step in the Calculation dialog clears that step's stored precomplex data,
  which can no longer be recreated.

## [0.15.0] - 2026-09-14

### Fixed

- Avoid decoding unchanged embedded image sources on each geometry update,
  reducing work during rotation previews while retaining input validation and
  immutable source pixels.
- Reject atom annotation IDs that refer to the same atom after normalization,
  instead of silently retaining only the last charge or radical annotation.
- Bound graph-patch request reads to the existing byte limit, even when the
  file size reported before reading is stale.

### Changed

- Bind editing-history commands to explicit operations instead of passing the
  entire canvas through Undo/Redo. Preserve transaction ordering, savepoints,
  scene restoration and independent history for each canvas.
- Share calculation-step preparation and test setup helpers, and verify the
  complete declared package contents in both wheel and source distributions.
- Extend desktop/CLI edit regressions to explicit bond order/style changes,
  checking directed graphics, unchanged document content, Undo/Redo and GUI
  restoration from both saved results. Keep GUI input policies distinct from
  explicit patches.
- Add same-input desktop/CLI atom-move regressions for dependent marks, ring
  geometry, stored depth, document preservation and Undo/Redo. Keep the existing
  shared geometry and distinct GUI/CLI execution policies.
- Move common component and charge/radical inspection to
  `chemvas.domain.document.inspection`, shared by document authoring and
  calculation preparation. Keep calculation-specific rules in their feature,
  retain the published Python root exports, and preserve document formats,
  validation results and CLI behavior.
- Establish continued reading of currently supported valid v7 documents as the
  compatibility baseline, with fixed native, editable-SVG, CLI and desktop
  regression examples. Keep the writer at v7 and separate reader support from
  its version; future incompatible format changes must retain v7 reading.
- Batch selection-outline updates when pasting multiple notes, and reuse figure
  export geometry within each request while preserving pre-paint limits and
  atomic output replacement.
- Replace the two template documents in `examples` with a gallery of three
  existing 600 DPI publication PNGs. Keep the editable first-scheme starter and
  link the recipes for recreating the gallery's native documents and SVGs.

## [0.14.1] - 2026-09-13

### Fixed

- Carry unambiguous ordinary C=C/C=N drawing geometry through identifiers,
  3D XYZ and calculation conversion without altering tetrahedral wedges.
  Ambiguous stereogenic ordinary double bonds require a corrected drawing or
  explicit crossed `double_either` marker. Unspecified SMILES double stereo uses
  that existing marker instead of acquiring an isomer from automatic placement.
  Specified E/Z SMILES insertion and axial stereo remain outside this support.
- Refuse automatic 3D preview, XYZ and calculation geometry for six-coordinate
  phosphorus, whose available UFF parameters can produce collapsed geometry.
  Drawing, native documents, identifiers and MOL output remain available; other
  parameterized structures are not blanket-rejected.
- Keep fully identity-mapped shared components out of the structural mapping
  search, so an already-mapped catalyst does not hide the reacting substrate.
  Existing substrate mappings remain constraints; suggestions still require
  review and do not infer a reaction mechanism.

## [0.14.0] - 2026-09-13

### Changed

- Simplify editing-history, rotation and 3D-preview internals, share connected-
  component traversal and CLI source-digest handling, and consolidate test
  fixtures. Existing document formats and CLI commands are unchanged.
- Avoid scanning the complete bond list for each disconnected component when
  preparing 3D previews and XYZ exports. Component order, atom IDs and chemical
  annotations are preserved.

### Removed

- Remove the unused Python `select_component` function and `ComponentSelection`
  result type. Direct callers should use `select_components(state, [atom_ids])`
  with a complete component's atom IDs from `inspect_components(state)`.
  Desktop and CLI commands and document formats are unchanged.

### Fixed

- Normalize Molecule Info canonical SMILES to omit ordinary drawn hydrogens
  while preserving tetrahedral stereo and special hydrogens. Molecules with
  charged or radical hydrogens retain their explicit-hydrogen spelling.
  Drawing, document and calculation atoms remain unchanged; this does not add
  native isotope, atom-map or alkene E/Z support.
- Fit attached arrow labels to their shaped glyph bounds when sizing figures,
  excluding empty text-layout margins while retaining multiline and script
  placement. Picking and on-canvas label placement stay unchanged. The existing
  glyph measurement is shared with layout checks, including Qt's script-baseline
  rounding. Arrow labels retain layout-box bounds when bitmap/color-font tables
  are detected; free Notes also retain layout-box bounds to protect rich-text
  decorations and automatic list markers.

## [0.13.0] - 2026-09-12

### Changed

- Give charge and radical marks independent display colors, preserved through
  history, native documents, clipboard selections and editable SVG. Native v7
  and clipboard v2 accept optional hex mark colors; older releases without this
  field reject explicitly colored marks. Existing uncolored documents still load.
- Complete the English/Korean agent authoring reference with settings, scene
  fields, request v2 and tested composition → template → patch examples. Clarify
  private output permissions, stereo/geometry/mapping limits and profile-2
  sampling semantics without changing the machine handoff contract or profile.
- Make GUI Group include whole connected molecules; explicitly regrouping an
  older partial group repairs its membership without migrating documents on load.
  Keep direct ungrouped atom movement available for local drawing corrections.
- Lead the English README with the editable desktop-to-agent-to-desktop workflow.
  Remove the duplicate static reaction-scheme image from both READMEs, keeping
  the walkthrough GIF.

### Fixed

- Keep Select/Move drag previews following the pointer outside the sheet, with
  unchanged release, cancellation and history behavior. Keep drawing and
  hover-based atom/bond editing sheet-limited, and explain blocked attempts with
  guidance to move existing content back onto the sheet.
- Preserve MOL V2000 double-bond stereo flag 3 as an explicitly unspecified
  `double_either` bond, drawn with crossed lines and retained through native
  documents, clipboard, editable SVG, history and MOL export (including aliases).
  Reject non-double uses and prevent display-only bold/dotted/position edits from
  clearing the marker. Native v7 and clipboard v2 accept the new style; older
  readers reject it. This does not add E/Z inference or stereoisomer guarantees.
- Mirror equilibrium arrows exactly, preserving long/short harpoons and their
  label associations through history, native documents, clipboard selections and
  editable SVG. Native v7 and clipboard v2 accept an optional equilibrium-only
  `mirrored` Boolean; older readers reject documents containing the new field.
  Refuse Flip before changes when a selected equilibrium arrow has coincident
  endpoints, with guidance to separate them first.
- Reuse the dirty check's document digest within the same autosave collection,
  avoiding a second full-state hash for ordinary modified drawings. Live-state
  collection and dirty checking still run; this is not an idle snapshot cache.
- Make New Canvas inherit the current document's sheet, bond, arrow and text/note
  settings into an independent empty window, without copying contents, backing
  paths or history. Keep startup defaults and opened documents' own settings.
- Keep otherwise invisible isolated carbon as an explicit `C` when its last
  bound charge/radical mark is removed or reassigned, in the same undoable edit.
  Ignore repeated stationary eraser frames that could remove the newly shown
  atom. Preserve ordinary atom/bond deletion and document-opening behavior.
- Apply document text font/color changes to existing arrow labels immediately,
  keeping their appearance consistent through Undo, reopening and figure export
  while preserving explicit arrow colors and individually formatted note text.
- Restore exact structure, caption and arrow geometry when undoing Arrange
  Scheme. Returning to the saved document clears its modified marker; earlier
  unsaved edits remain marked as modified.
- Refresh scroll bounds after committed edits, Undo/Redo and canvas activation,
  keeping off-sheet content reachable and shrinking empty margins after deletion.
  Fit to Window refreshes the scroll range while continuing to fit the sheet.
- Show selected charge/radical marks' chemical owners with transient guides and
  a distance warning; moving a mark retains its owner. Add explicit right-click
  reassignment with a highlighted atom chooser, preserving position/color and
  recording both atoms' electronic states in one Undo/Redo edit.
- Reopen documents and recover unsaved snapshots made with the minimum arrow
  head size (0.1) or note line spacing (0.8). Compare decimal settings bounds
  consistently while retaining strict rejection of invalid or lossy numbers.
- Require an explicit Color-tool swatch before painting, show the chosen swatch,
  and support coloring bound and free charge/radical marks without recoloring
  their atoms. Explain why coloring an implicit carbon has no visible effect.
- Fit the initial 3D preview to depth-adjusted atom footprints and clip molecule
  painting to its viewport, keeping the title, formula and molecular weight
  clear during zoom and rotation.
- Preserve current bond selection through bond-edit Undo/Redo so subsequent
  MOL and selected-molecule conversions retain the selected chemistry.
- Keep atom-bound charge/radical marks attached and restyled during bond-length
  changes, with exact geometry restoration through history. Reflect loaded
  lengths above 200 px and fractional values without accidental focus commits.
  Independent annotations retain their existing absolute-placement behavior.
- Apply Single, Double and Triple Bond-bar choices directly to existing bonds,
  preserving no-op history, and explain unsupported dotted-double overlays.
- Open Ring Fill as a palette with Select active, keeping the toolbar and
  status consistent instead of leaving a previous destructive tool armed.
- Select or erase a foreground note instead of reaching through it to a bond
  or invisible carbon hit target; keep visible structure and handle priority.
- Apply Save's calculation-plan draft consent to whole-document editable SVG.
  Preserve copied groups in selection editable SVG and disclose that partial
  exports omit the Calculation Plan and reopen using the original sheet settings.
- Preserve existing calculation-step and surviving-state order when editing,
  appending only new IDs. Reviewed geometry still binds the whole plan, so an
  unrelated step edit can still make a review stale.
- Report the first rejected precomplex placement's measured clash/contact
  details and distinguish missing candidates from candidates awaiting review.
  Keep candidate generation, ranking and blocked handoff behavior unchanged.
- Support multiline arrow labels across editing, preview and figure exports.
  Preserve nonblank raw text, edge line breaks and no-op Redo history; keep long
  previews scrollable and block over-limit input without silently truncating it.
- Avoid redundant autosave hashes for clean saved and recovered-unsaved
  documents. Keep strict snapshots and recovery checks; full-state collection
  and ordinary dirty/edit hashing remain.
- Apply Text commands consistently to an editing range or whole selected notes,
  including marquee selections. Adjust mixed font sizes per run, keep text
  selections across font-menu popups, and set the new-note font default when
  no note is selected. Explain Text commands that have no selected target.
- Expose document-wide Note Appearance controls for fill, border, padding and
  line spacing. Keep existing/new/reopened notes consistent and preserve exact
  prior rich text through Undo/Redo and failed style/history changes.
- Choose an individual image in Image Properties when several images are
  selected or grouped, without breaking the group or changing other panels.
- Fit atom-label exports to painted glyphs instead of text layout boxes, keeping
  normal label picking, charge/radical placement and calculation ID positions.
  Notes and arrow labels retain their existing layout bounds.
- Ask before saving a drawing whose reviewed precomplex pair is stale or invalid.
  Cancelling preserves the drawing and destination; saving keeps an editable
  draft and its review data without claiming calculation readiness.
- Compress TIFF exports with lossless LZW while preserving pixel values,
  transparency and output DPI.
- Copy induced bonds, complete ring fills and atom-bound marks with atom/bond
  selections, matching native clipboard content and selection figure exports.
  Keep Qt text-selection frames out of copied images and visibly explain invalid
  native clipboard data without falling through to an unrelated image flavor.
- Tie molecule-identifier copy feedback to the button's lifetime and restart it
  on repeated clicks, avoiding callbacks into a closed 3D information window.
- Coalesce selection-outline work during Select All and Undo/Redo. Reuse current
  atom-label clipping geometry across movement while checking changed text,
  font, transforms and stroke width; document validation remains uncached.
- Fuse rings onto the unoccupied side of concave chair edges, including rotated
  and reversed-winding drawings. Include visible caption-box fills and borders
  in Arrange Scheme spacing so boxes clear structures and neighbouring captions.
- Explain unsupported image imports with PNG/JPEG conversion advice and retain
  the offending image entry number in composition errors.
- Avoid decoding existing embedded images again when inserting or pasting new
  images. Keep strict incoming-image validation and aggregate resource limits.
- Restore initial canvas focus and Tab traversal after note editing; show focus
  on styled context/status buttons and enable keyboard reset/exact zoom entry.
- Update group membership with structure additions and member deletion, retaining
  the surviving group and restoring membership through Undo/Redo. Guide users to
  regroup before connecting different groups, and explain why Group needs more
  than a single molecule.
- Cancel pending pointer edits before Undo/Redo, Cut/Delete, Paste, grouping and
  object-edit shortcuts, preserving the selected tool and focused text editing.
  A late mouse release cannot publish a discarded gesture or erase Redo.
- Preserve other molecules' drawing depth when a Perspective gesture changes
  the projection frame; restore the complete coordinate inventory on Undo/Redo
  and cancellation, and retain it through save/reopen.
- Allow explicit graph patches to repair invalid alias attachments in a
  structurally valid drawing. Inspection remains strict, and the complete result
  must pass document, electronic annotation and Calculation Plan validation.
- Restore exact atom and scene-item geometry for Select/Move drag Undo/Redo,
  including bound charge positions and ring fills, without dirty float residue.
  Direct atom/bond drags update ring fills immediately.
- Keep SMILES insertion previews visible across high-DPI canvas viewports by
  distinguishing logical widget dimensions from physical image dimensions.
- Apply document-wide arrow width/head and orbital phase changes immediately,
  with exact Undo/Redo and synchronized decimal controls. Make sheet orientation
  undoable and keep off-sheet objects reachable after changes and reopening.
- Preserve blank paragraphs and natural-width multiline note alignment; paint
  note boxes behind text. Expose orbital resize handles and molecular-orbital
  controls, and allow the first drag to move TS brackets. Disambiguate recent
  filenames, deduplicate symlink aliases and promote already-open documents.
- Rotate notes, images, shapes and brackets around the common selection pivot
  while keeping their contents upright; flip complete selections around one
  pivot. Restore exact document/selection/history on grouping or transform failure.
- Refuse perspective rotation of affected wedge/hash components before mutation,
  and remove newly created perspective caches on first-gesture Undo or cancellation.
- Find occupied ring sides and selected ring fills from graph cycles, including
  SMILES imports without decorative fills. Keep fill/history failures atomic and
  allow native CLI regular-ring fusion on plain double bonds. Avoid local chair
  sprout crossings, correct right 270-degree arcs and near-vertical label sides,
  and distinguish clicks from small pointer wobble for Line/Arrow gestures.
- Keep an arranged region near its original location, with relative wrap budgets;
  identify unsupported image groups using the dialog's row/group numbers.
- Use fixed 96 logical DPI for desktop and CLI scene fonts. Reject dimensions
  that round below one output point/pixel and exclude completely unpainted shapes
  from export bounds without removing them from editable documents.
- Reject unknown startup options before Qt, while retaining supported Qt window
  options. Diagnose invalid native fields, Unicode, oversized mark text and PNG
  trailing data at shared input boundaries. Display arrow-label length limits.
- Use one assigned graph for SMILES/InChI, preserve supported bridgehead-N stereo,
  and reject lossy tetrahedral SMILES depictions or unconsumed wedge/hash stereo
  instead of silently changing interpretation. Distinguish aromatic sanitation
  failures and report conversion failures using Chemvas atom IDs.
- Require complete force-field parameters for 3D generation. Canonicalize paired
  component/conformer order in precomplex provenance, preflight supported endpoint
  topology, and expose exact-geometry duplicate counts in inspection only.
  Geometry convergence remains distinct from scientific acceptance.
- Show and enable copying molecule identifiers before slow 3D work completes,
  retaining stale-request/cancellation guards. Place initial charge marks away
  from incident bonds and unify actionable missing-RDKit installation messages.
- Separate atom-label picking from document margins so nearby bonds and attached
  charge marks remain editable. Charge shortcuts cancel an opposite mark or
  place a new mark without overlapping that atom's existing marks; Mark preview
  and click share their binding.
- Record exact selection geometry for nudge/alignment Undo/Redo and preserve
  existing perspective depth through 2D transforms. Batch selection refreshes
  during movement and paste. Preserve exact independent-mark offsets on drag
  Undo, and restore the existing savepoint when a drag returns to its origin.
- Resolve all Quit prompts before closing windows and preserve the final complete
  session list. Keep restored untitled names distinct, retain the recovery notice
  through startup, and reuse blank drawings for File Open / Open Recent. Warn
  about abandoned snapshots in alternate app-data locations without consuming them.
  Decline new OS file opens during Quit; imported nonempty drawings are not reused
  as blank windows. After all close prompts are accepted, remember saved paths
  without requiring a new snapshot of discarded drafts or stale calculation plans.
- Enforce figure-export size budgets for default and column presets as well as
  explicit limits. Keep embedded PNG/JPEG text metadata out of rendered SVG
  images while preserving the original bytes in editable documents. Use custom
  PDF page sizes and fit painting to their rounded dimensions.
- Keep bond ends outside the open interiors of atom-label glyphs such as C, N,
  and H without using the labels' picking padding as drawing geometry.
- Preserve overlapping atoms when opening, pasting, or inserting SMILES, so an
  imperfect agent-produced drawing remains editable instead of losing atoms or
  failing to open. Undo/Redo preserves the inserted and original graphs.
- Confirm before saving over a file changed externally, or over the original
  path of a recovered drawing with no verified saved-file baseline. Preserve
  unreadable recovery snapshots for investigation and open additional dirty
  recoveries of one path as unbound copies.
- Make calculation-plan edits undoable and failure-atomic. Opening the editor
  no longer replaces a topologically stale plan; shared-state charge corrections
  are supported, no-op edits preserve order and reviews, identical endpoint IDs
  are rejected, and mapping-table construction avoids repeated document scans.
  Saving an inconsistent or stale plan now asks before writing or omitting it.
- Preserve projected depth when Graph Patch moves an atom; remove only ring
  fills invalidated by a removed cycle edge. Trim created/updated element labels
  and reject composition control points on non-curved arrows.
- Regenerate wedge/hash directions after abbreviation-expansion layout, preserve
  remaining implicit hydrogens on partially explicit heteroatoms, and normalize
  redundant MOL valence fields only when RDKit confirms an unchanged molecule.
  Racemic CXSMILES flags, all supported dotted contacts (including outer double
  variants) at chemical-conversion boundaries, and
  unsupported multiple-bond abbreviation attachments are rejected explicitly.

## [0.12.0] - 2026-09-11

### Added

- Korean versions of the user and contributor guides: the reference, CLI,
  scheme-layout, publication and image-objects guides, the media, examples and
  packaging READMEs, and CONTRIBUTING, RELEASING and the code of conduct now
  each have a `.ko.md` twin linked from the top of the page, with the same
  figures, GIFs and diagrams and with every command and example kept verbatim;
  the Korean README points at the Korean guides.
- Figures and diagrams in the guides: the CLI guide opens with a flowchart of
  how the commands chain and shows the composition, template-insertion and
  Graph Patch examples rendered; the scheme-layout guide shows arrange, align-y
  and wrapping before and after, plus an Arrange Scheme walkthrough GIF; the
  publication recipe shows its three output figures; the image-objects guide
  opens with an Insert Image / Image Properties walkthrough GIF; the
  architecture guide gains a layer diagram and a render-flow diagram.
  `scripts/render_doc_figures.py` regenerates the figures from the documented
  commands.
- Four short walkthrough GIFs in the reference guide, captured from the
  application: drawing a structure, arrows and labels, select/move/rotate/align,
  and chemistry I/O. `scripts/capture_walkthroughs.py` regenerates them on the
  harness the first-scheme capture now shares.

### Changed

- Shorten both READMEs to a front page: what Chemvas is, install, the first
  reaction scheme, three script commands and where the documentation lives.
  The feature narrative and the CLI option walkthrough now live only in the
  linked guides.
- Close the blank gaps between the top toolbar's button groups (after
  Brackets and after Orbital); the tool buttons now form one continuous row.
- `OH`, `NH2`, and `SH` labels must carry exactly one single bond (wedge or
  hash allowed) and no charge or radical mark. A document that breaks this
  rule is now rejected by `inspect`, `inspect-document`, `compose-document`,
  `insert-template`, `apply-patch`, `attach-plan`, `pack-step`, and the
  Calculation dialog, where 0.11.0 accepted it. Use an element label for a
  charged or radical atom.
- Recapture the first-scheme walkthrough GIF, still and example exports
  against the current interface, where the SMILES field sits on the Ring
  tool's options bar; the walkthrough script chooses that tool first. The
  example drawing itself is unchanged; its SVG and PNG are re-exported with the
  current bond-to-label clearance.

### Fixed

- Preview an inserted SMILES structure as it will actually be drawn. The
  hover ghost is now the real canvas rendering of the converted model at half
  opacity, so ring double bonds sit inside the ring, heteroatoms show their
  labels and bonds stop short of them; previously the ghost drew every atom
  as a dot and every double bond as two full-length parallel lines.
- Show the structures of a reopened document that also contains embedded
  images on the first paint of a native window; on macOS they could stay
  invisible until the selection changed. Images are now restored before the
  molecular graphics.
- Remember the last confirmed Export Figure format within each window; cancelling
  the options dialog leaves the previous format selected for the next export.
- Keep the status-bar drawing hint current: restore it when a toolbar status
  tip or timed message clears, and refresh it when keyboard shortcuts or
  Select All change the active tool.
- Calculate Molecule Info identifiers for neutral terminal `OH`, `NH2`, and `SH`
  labels. `NH2` and `SH` join the alias table, so the 3D preview, XYZ export,
  and calculation handoff accept them as well; the attachment rule these three
  labels now enforce is listed under Changed.
- Export Figure writes the chosen format under a matching file extension. A
  name typed with a different format's extension (`figure.pdf` while the dialog
  is set to SVG) is retargeted to the format being written instead of leaving
  the other format's bytes under a misleading name; replacing an existing file
  under the corrected name is confirmed first. Extensions that name no export
  format are still left alone.
- Explain a failed Export Figure write in the dialog: a missing folder, a permission
  refusal, or a full disk are described in place of the raw errno text and the
  temporary staging path the user never chose.
- Correct the reference guide's SMILES entry instructions to use the Ring
  options bar, and drop the first-scheme guide's note that PyPI 0.8.1 lacked
  the arrow-label outlining fix.

### Removed

- The preview-geometry API of the SMILES insertion feature, superseded by the
  rendered preview picture: `SmilesPreviewGeometry`, `SmilesPreviewPlan`,
  `SmilesPreviewSnapshot`, `build_smiles_preview_geometry`,
  `build_smiles_preview_snapshot`, `plan_smiles_preview_update`, and
  `snapshot_smiles_preview_geometry` from `chemvas.features.insertion`;
  `smiles_preview_snapshot` and `apply_smiles_preview_geometry` from
  `chemvas.ui.preview_scene_renderer`; `apply_smiles_preview_geometry_for`
  from `chemvas.ui.preview_scene_access`; the `smiles_preview_snapshot`
  methods of `InsertController` and `InsertSmilesService`; and the
  `smiles_preview_bond_items` and `smiles_preview_atom_items` fields of
  `CanvasInsertState`, replaced by `smiles_preview_picture`.
  `clear_smiles_preview` and `clear_smiles_preview_for` now return an empty
  list, the replacement item pool, instead of the old three-tuple; the
  removed items are not handed back.
- `TOOLBAR_GROUP_GAP_PX` from `chemvas.ui.main_window_panel_toolbar`, together
  with the toolbar group gaps it sized.

## [0.11.0] - 2026-09-10

### Added

- Embed original PNG and JPEG images using **File ▸ Insert Image…**, clipboard
  paste, or `compose-document`. Move images with the selection tool and edit
  their size, original aspect ratio lock, and opacity in
  **Edit ▸ Image Properties…**. Native documents and editable SVG retain the
  source bytes; figure exports include the complete raster. The document format
  stays version 7: a drawing without images opens in any Chemvas as before, but
  a drawing that contains an image is rejected by Chemvas 0.10.2 and earlier.
  See [image objects](docs/IMAGE_OBJECTS.md) for limits.
- Turn a selection by dragging the rotation handle above its frame. The frame
  appears around two or more selected atoms or a rotatable arrow, line, or
  orbital; hold Shift to snap the sweep to 15° steps. The selection turns about
  the same centre as **Edit ▸ Rotate…**, the drag undoes as one step, and
  Escape cancels it.
- Export one document to a single-page vector PDF with `render-document`.
  It reuses the desktop PDF exporter, keeps the physical size, leaves the
  source untouched, and refuses to overwrite an existing output. `--dpi` sets
  the PDF paint resolution; PDF bytes are not reproducible across runs because
  Qt writes identifiers and timestamps into the metadata. `--min-font-pt`
  remains SVG and PNG only.
- Add **File ▸ Close Window** with the platform's standard shortcut (Command-W
  on macOS), keeping the existing save, cancel and shutdown handling.

### Changed

- Group the status bar's zoom controls into one outlined pill.
- Fold the rarely used arrow kinds (favoured equilibria, inhibition and the
  three arcs) into one menu button on the Arrow options bar that shows the
  kind picked last, so the everyday kinds get room.
- Move the SMILES field and its Insert button from the top toolbar to the
  Ring tool's options bar, beside the ring templates; Insert is now an
  outlined button like the bar's other actions.
- Move flip, rotate, align and distribute into the Select tool's options bar,
  which also opens for the Perspective tool and for **Edit ▸ Rotate…**, which
  now switches to the Select tool; the top toolbar now holds only drawing
  tools. Tools without options leave the bar empty instead of showing a hint.
- Redraw the toolbar icons in one line language: the atom tool is an A, the
  text tool a T, the ring tool a benzene hexagon, the orbital tool an upright
  p orbital, the mark tool a plus over a minus, and the line tool a segment
  with its two ends. Icons render larger (20 px in the toolbar, 18 px in the
  options bar) and the active tool keeps its tinted, outlined pill.
- Set the top toolbar's button groups apart with a gap instead of a
  divider line.
- Draw every selection as one thin outline in the accent colour instead of a
  translucent fill: bonds get a band that follows them, labelled and lone
  atoms a rounded box or ring, arrows, marks, shapes and orbitals an outline
  around their shape, and notes a solid box. The drawing keeps its own
  colours while selected; arrows and shapes are no longer recoloured or
  thickened. Group boxes stay dashed.
- Handles are hollow circles that keep their size on screen at any zoom
  (edge-midpoint resize handles are smaller than corner and endpoint handles).
  A handle that has taken another item's endpoint is still shown filled.
- Tint the hover ring with the selection accent instead of grey.
- Raise the `.chemvas` document limit from 8 MiB to 96 MiB for
  `compose-document`, `render-document`, `check-layout`, `arrange-scheme` and
  clipboard payloads, so embedded images fit; editable SVG accepts a 256 MiB
  file with a 96 MiB native payload. Desktop **File ▸ Open…** and session
  restore, which had no size cap before, now apply the same 96 MiB limit.

### Fixed

- Explain failed height limits with the measured output height and desktop
  controls while preserving existing files and command-line diagnostics.
- Measure PDF height limits against the native page geometry, including
  whole-point rounding and standard-paper matching.
- Keep unchecked checkboxes visible against the desktop dialog background,
  including when an export option is unavailable.
- Explain failed minimum-font export checks with measured sizes and corrective
  actions in the desktop dialog while preserving command-line diagnostics.
- Report unrecognized command names before starting Qt. Reject unrecognized
  desktop arguments after Qt consumes its options, before opening a window or
  restoring a session.
- Show Chemvas in the macOS application menu when launched through the standard
  framework Python bundle. Preserve names supplied by other application bundles.

### Removed

- `SelectionHighlightStyler` and `selection_highlight_styler_for`
  (`chemvas.ui.selection_highlight_styler`), `selection_highlight_styler_for_access`,
  the `set_selection_highlight`, `clear_selection_highlight` and
  `apply_selection_style` methods of `CanvasHandleController`, and the
  `selected_highlight_items_for`, `set_selected_highlight_items_for` and
  `selection_stroke_delta_for` accessors with the `selected_items` and
  `stroke_delta` selection-style fields: selections are outlined, no longer
  restyled.
- `SMILES_RENDER_BUTTON_STYLE` from `chemvas.shell.theme` and
  `chemvas.shell.toolbar_styles`; Insert uses the options bar's action style.
- `build_rotate_page` and the `rotate` options page, replaced by
  `build_select_page`. `build_template_page` now requires `begin_smiles_insert`;
  `build_panel_toolbar` drops its `create_toolbar_button`, transform controller
  and insert controller arguments, `MainWindowUIAssemblyService` drops the
  latter two; `create_handle_item` drops `size` and returns an ellipse item.

## [0.10.2] - 2026-09-09

### Added

- Add a local Windows x64 installer build with per-user installation, a Start
  menu shortcut, and `.chemvas` Open with registration. Preserve existing
  default-app choices and saved drawings on uninstall.
- Bundle a console companion, `chemvas-cli.exe`, alongside the windowed desktop
  executable. Direct console commands sent to the windowed executable to the
  companion with a visible notice. Public signed installers are not released yet.

### Fixed

- Keep equilibrium-arrow shafts compact relative to their stroke width and
  bond spacing. Match the equilibrium toolbar icons to the canvas geometry.

## [0.10.1] - 2026-09-09

### Added

- Check native sheet containment without pairwise collision work using
  `check-layout --sheet-only`. Reports explicitly distinguish boundary-only
  results from collision checks and retain document-size and record limits.
- Bind the publication examples' layout checks and exports to the same saved
  drawing bytes, retaining the layout report hash in each figure manifest.

### Fixed

- Include visible molecular structures, arrow bodies, marks, ring fills,
  orbitals and TS brackets in the shared sheet-boundary diagnostics. Keep normal
  Save/Open and all native coordinates unchanged; physical export sizing does
  not stand in for a drawing that fits its editable sheet.

## [0.10.0] - 2026-09-09

This release adds explicit comparison-layout controls and corrects abbreviation
attachment placement. The `.chemvas` document format remains version 7.

### Added

- Choose named note roles in Arrange Scheme instead of guessing captions from
  their positions. Compare explicitly named row groups and optionally place
  caption stacks close to their individual structure blocks.
- Apply an explicit color to chosen reaction arrows and their attached labels
  through the shared GUI/CLI layout path, retaining other drawing styles.
- Provide a small-format, native comparison example with complete reaction rows
  and explicit labels, without inferring chemistry or deleting content to fit.

### Fixed

- Keep the attachment glyph of reversible abbreviations such as OMe/MeO on the
  bonded atom for vertical and steeply angled bonds, rather than centering the
  whole label. Preserve typed order for a vertical bond and reuse directional
  display reversal for left/right approaches without changing the stored label.
- Include attached arrow-label ink in layout collision diagnostics and their
  pre-Qt work budget. Report diagnostic coverage separately from publication
  readability and semantic design review.

## [0.9.0] - 2026-09-09

This release adds explicit scheme layout and print-size controls for publication
figures. The `.chemvas` document format remains version 7.

### Added

- Arrange explicit structure/caption blocks with `layout-document`, using native
  painted text bounds, aligned caption baselines and persistent GUI groups.
  Optional row-width budgets wrap complete blocks and continuation arrows.
- Arrange existing structure/caption groups from **Edit ▸ Arrange Scheme…**, with
  explicit row/order/arrow choices, optional wrapping and single-step undo/redo.
- Align molecular drawings only with `layout-document` mode `align-y`, preserving
  X coordinates, notes and groups. Explicit parts and reference blocks control
  independent fragments and the molecular reference.
- Insert native regular-ring, benzene, chair and boat templates through
  source-pinned `insert-template`, with dry-run and non-overwriting output.
- Set a specified ordinary terminal bond angle with Graph Patch
  `set_terminal_angle`, preserving bond length and rejecting unsupported stereo.
- Request physical export widths and optional height limits in the CLI and
  **Export Figure**. Check final printed glyph sizes, including scripts, for
  whole-canvas SVG/PNG without changing the source fonts.
- Detect visible atom-label–nonincident-bond and attached-charge–bond ink
  overlaps, including charge contact with its own incident bond.
- Provide a reproducible publication recipe with native ring metadata, real
  scripts, common nominal print scale and measured SVG/PNG font reports.

### Fixed

- Scale bond-to-label clearance with the actual painted pen width and leave a
  proportional visible gap, including ordinary, parallel, wedge and hashed bonds.
- Use native rich-text glyph geometry for note SVG and PNG exports, including
  mixed point/pixel fonts and scripts, with pixel-resolved list markers.
  Preserve the editable note HTML and fonts in the document.
- Choose fresh stereobond hatch counts from the label-trimmed visible stem to
  reduce crowding at compact figure scales. Canvas and export use the same count.

## [0.8.4] - 2026-09-08

### Added

- Report visible atom-label overlaps with notes or other labels and painted
  arrow-to-structure crossings in layout diagnostics, with bounded preflight work.
- Compose native TS brackets and bounded mixed-format note runs, including
  subscript and superscript text, without accepting arbitrary HTML.
- Preserve per-arrow colors through document and clipboard round trips and
  geometry edits. Documents containing the new optional color field require a
  Chemvas build that supports it.

### Fixed

- Trim bonds to the painted atom-label outlines with a small stroke-aware gap,
  rather than the empty text-box margins, without shrinking selection targets.
  Account for parallel strokes and filled bond widths so compact endpoints do
  not cross letter shapes or subscripts.
- Route Edit menu commands to focused single-line text inputs such as the
  SMILES field. Show the input's text Undo/Redo availability instead of the
  drawing history while editing text.
- Show platform-native shortcuts and text-aware descriptions in the clipboard
  menu hints.
- Refresh the unsaved-change indicators immediately after changing the canvas
  orientation.
- Open MOL files supplied on the command line through the same document-loading
  path used by the desktop app.
- Ask users to select a molecular structure before opening the MOL export save
  dialog when the canvas selection contains no structure.

- Render atom labels with their individual stored colors after restoration and
  label updates, rather than resetting them to the global text color.
- Derive composed curved-arrow heads from their kind when the `double` flag is
  omitted, and reject a contradictory explicit flag.
- Report the arrow index and label field for invalid composition labels, with
  guidance to omit unused sides, instead of a generic invalid-file error.

## [0.8.3] - 2026-09-08

This maintenance release fixes group movement after Redo and window feedback,
and makes reaction-condition editing easier to check. The `.chemvas` document
format remains version 7; existing supported documents do not need migration.

### Fixed

- Restore complete group selection after Undo/Redo before the next drag, so a
  pasted ring and its sidechain move together with the group's annotations.
- Keep tool, selection, and zoom feedback attached to the destination window
  when opening a document in a new window.
- Update the status bar's document name and unsaved marker after saving,
  renaming, editing, and Undo/Redo without replacing the current feedback message.
- Initialize headless Qt with its platform default font family, avoiding the
  missing generic-font warning when checking layouts on macOS.

### Changed

- Preview arrow labels while typing and explain explicit subscript and superscript
  ranges with chemical-formula examples.
- Show how to edit arrow and line labels, and how to enter and finish note editing,
  in the drawing tool hints.

## [0.8.2] - 2026-09-07

This maintenance release improves selection and text-editing workflows, preserves
copied groups, and keeps arrow-label typography intact in vector exports.
The `.chemvas` document format remains version 7. Grouped clipboard payloads
include membership that older versions may reject; use matching versions when
copying groups between running instances.

### Fixed

- Preserve note spacing, tabs, and empty paragraphs through document Undo/Redo
  and save/open without allowing external stylesheets or resource loading.
- Clear pasted/group-selected notes when clicking empty canvas or selecting a
  different object. Notes and shapes now move on the first selection drag.
- Move notes-only groups together from the first press on either member,
  including after selecting another object, with one-step Undo and Escape cancel.
- Keep copied groups independent of the originals, including mixed structures
  and annotations, with paste and its group membership in one Undo step.
- Switching away from Text commits the current note and returns keyboard/Undo
  input to the drawing. Text Undo no longer crosses completed editing sessions;
  undoing an emptied note also restores its text. Mouse drag and Shift-click
  select text naturally, and unsaved markers update while typing or formatting.
- Lines and arrows can be selected near their strokes and dragged on the first
  press. A small wobble during a click no longer moves them or adds an undo step;
  curved arrows no longer treat their interior as a filled click target. Picking
  uses a screen-space margin without changing the drawing or exported stroke width.
- Arrow labels now export as glyph outlines, retaining the canvas's text sizing
  and subscript/superscript positions in SVG figures and vector clipboard copies.
  The editable document and on-canvas label editing are unchanged.

### Changed

- Escape cancels active drawing/drag gestures and returns to Select. In a note,
  it commits the text and leaves editing so drawing shortcuts work again.
- Refocused the introduction and branding on reaction schemes, figure export,
  and scriptable document workflows, with a first-scheme tutorial and an editable
  example. Toolbar hints now describe shortcuts without a product comparison;
  the key bindings are unchanged.

## [0.8.1] - 2026-09-07

This maintenance release fixes SMILES bond-type handling, perspective movement,
and note selection counts, and consolidates editor and export responsibilities.
The `.chemvas` document format remains version 7 and Calculation Plan remains
version 2; existing supported documents do not need migration.

### Fixed

- Reject SMILES with unrepresentable bond types instead of silently converting
  dative, unspecified, or higher-order bonds into ordinary single/triple bonds.
- Preserve drawing perspective coordinates when moving a rotated structure, so
  subsequent rotation and clipboard operations keep its depth information.
- Count a selected note once when both Qt selection and note-selection state
  refer to it, including after paste and group selection.

### Changed

- Document replacement and scene reset use the history service's stack policy.
  Recorded structure builds retain their pre-build savepoint through history
  recording, and benzene template insertion no longer nests recorded builds.
- Figure-export preflight and rendering share plan resolution. Perspective
  rotation, movement, and clipboard placement share projection geometry.
- Arrow creation and curved-path editing share path/head construction, and tool
  menu actions carry kind IDs instead of deriving behavior from display labels.
- Calculation validation and reporting reuse a request-local component inventory;
  step editing shares duplicate-step and reviewed-precomplex retention rules.
- Architecture checks scan the current UI package and reject empty inventories.
  Eager-import checks resolve imported modules consistently, and tests that only
  called their own mocks have been removed while real delegation checks remain.

## [0.8.0] - 2026-09-07

This release makes the endpoint snapping 0.7.0 introduced usable. The catch
is measured on screen rather than in the document, so it does not shrink as
the view zooms out; a mark says when an end has been caught; and carrying an
existing line onto another's end now joins them, which is how a scheme
assembled from pieces actually gets built.

The `.chemvas` document format is unchanged at version 7. No kind and no key
is added, so a document written here opens in 0.7.0 and one written there
opens here.

### Added

- Moving an arrow or line, or a selection containing one, now connects it:
  carrying an end within reach of another item's end joins them exactly and
  rings the meeting point, and carrying on past it leaves the drag where the
  pointer is. Drawing already snapped; assembling a scheme by moving pieces
  did not, so the ends never actually met.

### Changed

- The endpoint snap reaches twelve pixels from the cursor at any zoom.
  It was a fixed fraction of a bond length, which is eight pixels at the
  default zoom and fewer as the view zooms out, so a connector had to be
  released almost exactly on the endpoint to take it. A ring on the
  drawing preview now marks an end that has taken an existing endpoint,
  and an endpoint handle sitting on another item's endpoint is drawn
  filled rather than hollow.

### Removed

- Removed `snap_to_arrow_endpoints_for`, which the drawing snap funnel had
  replaced and which nothing outside its own module called, and
  `ENDPOINT_SNAP_FRACTION`, the fraction of a bond length the catch used to
  be measured in.

## [0.7.0] - 2026-09-07

This release is a set of drawing tools for kinetic and energy schemes: lines
that are not bonds, rate-constant labels, favored-direction equilibrium
arrows, arc arrows, endpoint snapping and endpoint drag handles, align and
distribute, and a snap-to-grid view option.

The `.chemvas` document version remains 7, and a drawing that uses none of the
new kinds still opens in 0.6.1. One that uses any of them does not: earlier
releases check an arrow's kind against a closed list and its keys against a
closed set, so the twelve new kinds — four line styles, six arcs, two favored
equilibria — and the optional `labels` key are each rejected.

### Added

- View ▸ Snap to Grid draws a faint grid of half a bond length on the sheet and
  snaps the points the Line and Arrow tools place, and the ends dragged with
  endpoint handles, curved arrows included, onto it. An existing endpoint
  still takes precedence, and the Shift angle lock outranks the grid; a click,
  and a drag shorter than one grid step, both read as a click. The grid is left
  unpainted while it would be too dense to read. The setting belongs to the
  canvas rather than the document, so each window keeps its own and it is not
  saved.
- Selecting an arrow or line and clicking it now shows a handle at each
  endpoint; dragging one moves that end, snapping to nearby endpoints, and the
  whole drag undoes in one step. Arcs keep their sweep and equilibrium arrows
  their harpoons, labels follow, and a drag that would shrink the item below a
  tenth of a bond length is refused. Curved arrows keep their existing control
  handle, and their endpoint handles snap and refuse a collapse the same way.
- Edit ▸ Align and Edit ▸ Distribute line up or evenly space the selected
  structures and objects in a single undoable step. A molecule moves whole
  even when only part of it is selected, and a group moves as one object.
- Arc arrow kinds (`arc_90_left`, `arc_180_left`, `arc_270_left` and their
  `_right` mirrors) draw circular arcs through the drag endpoints for
  catalytic cycles; holding Shift while dragging bulges the arc to the other
  side, and a mirror flip keeps the mirror image.
- Arrow and line endpoints snap to nearby arrow and line endpoints while
  drawing, and a Line-tool click without a drag places a horizontal level two
  bond lengths long.
- Arrows and lines can carry a label above and below, such as the rate
  constants of a kinetic scheme. Double-clicking the arrow opens a two-field
  dialog; `_` and `^` mark subscripts and superscripts, and braces group
  several characters. Labels are stored in the arrow's document state under an
  optional `labels` key, move with the arrow, and survive undo, copy, flip and
  rotation.
- Two equilibrium arrow kinds, `equilibrium_forward` and `equilibrium_reverse`,
  draw the disfavored harpoon at half length so a scheme can show which
  direction is favored.
- A Line tool draws plain, dashed, wavy, and bold lines that are not bonds, for
  energy-level diagrams and connectors. Holding Shift locks the drag angle to
  15° steps. Lines are saved as four new kinds in the document's arrow list.

### Removed

- Removed the two `RDKitAdapter` strict-label conversion methods and the
  unused unsupported-bond-style option of the tolerant builder; only the tests
  called them. Molecule Info identifiers, MOL/XYZ export and the 3D preview
  already go through the stereo-aware conversion builder, and atom-mapping
  suggestions keep the tolerant builder.

## [0.6.1] - 2026-09-05

### Fixed

- SMILES insertion now preserves absolute tetrahedral stereochemistry as
  wedge/hash bonds and refuses specified stereochemistry the canvas cannot
  represent. Molecule Info identifiers now use the same stereo-aware conversion
  as the 3D preview, while retaining the element-only identifier policy.
- Undoing deleted notes now restores their registry and equal-z stacking order,
  including grouped notes, so an otherwise unchanged document stays clean.
- Deleting atoms now retains their original charge/radical mark items for Undo,
  preserving order, grouping and appearance when mixed with standalone marks.
- Layout QA now intersects actual shaped text glyphs instead of note hit boxes,
  avoiding overlap warnings for whitespace between visible letters. Rich-text
  backgrounds, decorations and super/subscript positions remain part of the
  checked paint geometry, including wrapped and bidirectional text runs.
- Rich-text layout checks skip undecorated fragment scans and inspect only
  intersecting lines for decorated fragments in long wrapped paragraphs.
- Molecule Info now pauses 3D work when its window is closed, closes without
  blocking on an active RDKit preview, and no longer leaves the main Qt object
  tree for nondeterministic QApplication teardown or truncates the last-window
  session snapshot during the deferred close.
- Help > Chemvas on GitHub now uses the WSL browser bridge when available,
  instead of silently accepting Qt's unsuccessful Linux browser dispatch.
- Deleting and restoring atom charge or radical marks now keeps the chemistry
  model and selection information synchronized, including undo and redo.
- Calculation handoff now omits UI values from locked endpoints and constrains
  structure-based mapping suggestions with reviewed atom correspondences.
- Atom-label layout now follows pasted and edited bond geometry, preserves
  isolated-label typing order, treats lowercase carbon labels consistently,
  and keeps mapping identifiers clear of visible atom glyphs.
- Layout QA now honors dashed strokes and skips fully transparent shapes, while
  version 7 documents retain legacy font sizes above the current authoring cap.
- Explicit Note-tool selection now expands mixed groups, and changing away from
  the Select tool clears stale resize and rotation handles.
- Transaction rollback now remains available after a failed savepoint release
  and preserves equal-z scene ordering in scoped snapshots.
- Packaged documentation now uses PyPI-safe links and identifies RDKit as a
  calculation-handoff dependency; the modularization ADR now distinguishes
  local checks from CI smoke jobs and reports the measured Qt-import ratio.

## [0.6.0] - 2026-08-30

This release combines correctness fixes for document ownership, crash recovery,
headless Calculation Plan validation, and the test gate with a consistency pass
over the whole codebase — lint and type enforcement, one owner per convention,
and the 3.12 idioms the tree was already reaching for.

Separately, twelve import paths moved as part of the consistency work; they are
listed below. The top-level `.chemvas` document version remains 7; the reviewed-
precomplex freshness basis changed as described under Fixed.

### Added

- The `chemvas.features.calculation_bundle` package root now exposes
  `ComponentInventory`, `inspect_component_inventory`,
  `precomplex_basis_sha256`, `validate_reviewed_precomplex_pair`, and
  `validate_reviewed_precomplex_pairs`. The `chemvas.features.session` package
  root now exposes `is_valid_process_identity`, and the
  `chemvas.domain.transactions` package root now exposes `run_rollback_step`.

### Fixed

- Save As now refuses a destination already owned by another live canvas, and
  opening a symlink or hard-link alias activates the existing document instead
  of creating an independently editable copy. Saving through a symlink updates
  its resolved target without replacing the link itself; saving an existing
  hard-linked target is refused because atomic replacement would split its names.
  On macOS, identity comparison respects whether the containing volume is case-
  sensitive, so case-distinct files remain distinct where the filesystem does.
- Crash recovery now binds a session to both its PID and process-creation
  identity, so a recycled PID owned by an unrelated process no longer hides the
  crashed session. The manifest remains strict version 1 for concurrent older
  binaries, while a separate owner sidecar carries the new identity; legacy or
  unreadable identity metadata retains the conservative PID-only policy. A
  malformed or unreadable manifest is preserved when the owner sidecar cannot
  prove it orphaned; an old session is pruned only when valid owner evidence
  proves that its process ended or its PID was reused.
- Graph Patch refuses to publish a document when a reviewed precomplex pair
  becomes stale. `inspect-plan` now reports stale or non-atomic reviewed pairs as
  blocked with stable reasons, using the same validator as selection and
  `pack-step`. That validator also binds both endpoints to one source/environment
  provenance and includes the environment plus resolved charge/radical marks in
  the current basis, while display-only colors and label visibility remain
  editable. Precomplex candidates made with the older basis must be regenerated
  and reviewed before Graph Patch publication or `pack-step` handoff.
- Local and main-CI test discovery now includes nested `test_*.py` files instead
  of silently omitting them. `CHECK_JOBS=0` and other non-positive or malformed
  concurrency overrides are rejected rather than reaching `xargs` as unlimited
  parallelism; arbitrarily large positive values are safely capped at eight.
  Test files run concurrently in isolated processes, and nested paths receive
  collision-free failure logs.
- `inspect-document` builds one indexed component/bond/alias-attachment
  inventory instead of repeatedly scanning the full graph for each bonded
  component or atom.

### Changed

- The application chrome moved from `chemvas.ui.main_window_*` to
  `chemvas.shell`, dropping the prefix the package name now carries:
  `palette`, `stylesheet`, `theme`, `toolbar_styles`, `toolbar_buttons`,
  `icon_design` (was `main_window_design_icon_renderer`), `icon_factory`
  and `icon_pixmap_factory`.
- The graph algorithms, index operations and rotation policy moved from
  three `chemvas.ui.graph_*` modules to the `chemvas.features.graph`
  package.
- `chemvas.ui.scene_delete_logic` is now `chemvas.ui.scene_delete_plan`.
  It classifies live `QGraphicsItem`s, so the `_logic` suffix — which
  this project defines as Qt-free — was describing it wrongly.
- Tag-triggered publication now verifies that the tag matches the package
  version, its commit is contained in `main`, and that exact `main` commit has a
  successful completed push CI run before building distributions.

### Removed

- `RDKitAdapter.get_name_from_smiles` and the 18-entry SMILES-to-name
  table behind it. No production path called it.
- Twenty-two other forwarding methods that were unused outside tests and dead
  forwarding chains.

## [0.5.1] - 2026-08-27

Bug fixes only — no name on the public import surface changed. The one
change importers can feel is a narrowed signature, called out under
Changed.

### Fixed
- The text tool refuses to clear the symbol of a non-carbon atom. Deleting
  the prefilled symbol in the Atom Label dialog removed the label item but
  kept the element, so the drawing showed a bare skeleton vertex —
  indistinguishable from carbon — while SMILES, MOL, and every other
  export still carried the heteroatom. The empty input now fails with a
  message; entering C converts the atom, and clearing the label of a
  carbon atom hides it exactly as before.
- Hash (dashed stereo) bonds no longer keep a frozen mark count after a
  gesture that changed their length. Dragging or rotating a selection
  refreshes boundary bonds in place, deliberately reusing the existing
  items mid-gesture — but nothing ever re-derived the count when the
  gesture ended, so a stretched hash bond kept its original sparse marks
  through commit, undo and redo, and figure exports, while reopening the
  document rendered the same bond with the correct density. Gesture ends
  and history replay now rebuild a bond whose derived count changed;
  mid-gesture updates still reuse the existing items.
- Transform handles can now be grabbed where they overlap the structure.
  The press hit-test ranked atoms and nearby bonds above everything else,
  so a curved-arrow endpoint handle sitting on an atom label — or within
  the bond pick radius — could never be picked up: the click selected and
  dragged the molecule instead. Handles now take priority, matching the
  order they are drawn in.
- The 3D-rotate tool no longer swallows mouse releases that end no
  rotation. Marquee-selecting on empty canvas with the tool active left
  the dashed rubber-band rectangle stuck on screen until the next mouse
  move, because every release was consumed before reaching the view.
- SMILES insertion now rejects isotope labels instead of silently dropping
  them. The document model has no isotope representation, so inserting
  d2-ethanol (`CC([2H])([2H])O`) drew plain ethanol and `[13CH4]` drew
  plain methane — every formula, identifier, and export then described the
  unlabeled compound with no warning. Isotope-bearing input now fails with
  a message naming the offending labels, the same way the SMILES reader
  already refuses alias-shadowed element symbols and the MOL reader
  refuses the mass-difference field.
- The selection formula/MW readout in the status bar now accounts for
  charge and radical marks. It used to compute on a bare copy of the
  selected atoms that dropped the mark layer, so a drawn methoxide read
  CH4O / 32.04 — the neutralized skeleton with implicit hydrogens
  completed to neutral valence — while the 3D panel showed the correct
  CH3O- / 31.03 for the same selection. The readout now derives its
  charge/radical annotations from the same mark layer that MOL/XYZ export
  and the 3D panel read. Adding or removing an atom-bound mark refreshes
  the readout immediately even when the selection itself is unchanged, and
  the readout cache now keys on the selected content (elements, bond
  orders, marks) rather than the selected ids alone, so a label or mark
  edit under a held selection recomputes at the next refresh instead of
  serving the old value.
- Save As and the XYZ/MOL/figure export dialogs no longer overwrite an
  existing file silently when filename normalization changes the target.
  The dialog's own overwrite prompt checks the name as typed; appending or
  replacing the extension afterwards (`aspirin` or `aspirin.v2` becoming
  `aspirin.chemvas`) could redirect the write to a file the dialog never
  asked about, and the atomic writer then replaced it without warning.
  When normalization retargets the write to an existing file, Chemvas now
  asks before replacing it; a path the dialog already confirmed is not
  asked about twice.
- The 3D conversion path no longer exports the enantiomer of the drawn
  molecule. The conformer that RDKit reads wedge/hash chirality from was
  built on raw canvas coordinates, whose y axis grows downward; RDKit
  perceives depictions y-up, so every stereocenter came out with the
  opposite absolute configuration — silently, because the wedge-vs-hash
  difference survives a mirror flip. The conformer now negates y exactly
  like the MOL writer always has. This corrects XYZ export, calculation
  artifacts (both the geometry and its MOL block), the 3D preview, and
  the MOL-export fallback used when a drawing contains abbreviation
  labels, which previously disagreed with the plain MOL export of the
  same drawing. A regression test now pins the absolute configuration of
  both routes against each other and against fixed R/S references.

### Changed
- Removed the never-wired startup-file mode from the session-restore
  layers. Three layers of docstrings and tests described a policy where
  launching with a file suppresses reopening the cleanly-closed previous
  workspace — but no production caller ever used it, and the launch path
  has always restored the full workspace and then opened the requested
  file on top, as its own comment says is intended. Launch behavior is
  unchanged; the dead parameter, its docstring claims, and its pinning
  tests are gone, so the documentation now says what the app does. If you
  import `plan_restore` from `chemvas.features.session`, note that its
  `include_clean_session` parameter is gone — passing it now raises
  `TypeError`.
- The package-root surface guard now reads every module-level import binding
  — absolute and plain imports included, not only relative ones — so a
  removed re-export resurrected under an absolute spelling fails the guard
  the same way a relative one always did. Test change only; no import in any
  package root changed.
- Dropped an uncalled palette-menu method from the panel-toolbar test
  harness. Nothing has reached it since the production menu path went; the
  bans that keep that path removed are untouched.

## [0.5.0] - 2026-08-26

**If you import from `chemvas` in your own code, read the Removed section
first.** This release takes thirty-two names off the public import surface of
nine packages, and it changes what deleting a bond or an atom leaves behind on
the sheet. Everything else is bug fixes — see Fixed — and internal
housekeeping.

### Added
- Six names joined the public import surface: `SETTINGS_KEYS`,
  `VALID_ARROW_KINDS`, `connected_atom_components` and `included_atom_ids` on
  `chemvas.domain.document`, `fill_correspondence_gaps` on
  `chemvas.features.calculation_bundle`, and
  `selected_atom_ids_with_bond_endpoints` on `chemvas.features.selection`,
  which is the new name of a function listed under Removed. Nothing new was
  written: most of these are names the consolidation work below moved to a
  shared owner, which then had to be reachable from more than one module.

### Changed
- Corrected the module docstring on the graph index operations. Documentation
  only, nothing about the code changed — it called the whole module "pure"
  without saying what that meant, which read as side-effect-free even though
  the index helpers mutate in place the mapping they are handed. The docstring
  now says what "pure" is about here, namely what the module reaches: no Qt
  and no drawing surface, and no document type of its own — while recording
  that a neighbour it calls does pull the document package into the import
  closure. It also names the one operation that takes the whole graph state and
  writes a cache on it, with the reason its cache and its version have to
  arrive together.
- Removed five scene-access helpers, four of them called only by the test
  suite and the fifth stranded when those four went.
  Internal change only — no drawing, saving or exporting path reached any of
  them. Four of them wrapped a graphics-scene call the production code never
  made through this module: the whole-scene clear — which is not the live
  scene reset the document session, the canvas lifecycle and the SMILES insert
  all go through — the two item-group calls, and the canvas-scoped "can this
  item be added" probe. The fifth is the scene-scoped half of that probe: it
  lost its last caller with the probe and went in the same pass. The
  similarly named "is this item in the scene" pair stays, because the colour
  mutation service, the edit tools and the history commands still call it. A
  boundary test pins all five as removed, scoped to the module that defined
  them because the bare names read as prefixes of live surfaces elsewhere.
- Removed twelve orphaned glyphs from the design-icon SVG table. Internal
  change only — every icon the window, toolbars and context bars name still
  renders, checked by rebuilding the full reachable set (literal calls, the
  template label table, and every dynamically built arrow/preset/orbital/
  bracket/shape/stroke name expanded over its actual value domain). A render
  cannot carry that claim on its own — a name the table no longer holds draws
  the fallback glyph rather than raising — so the reachability rebuild is what
  it rests on. Eleven of the glyphs lost their
  last consumer when twelve icon accessors went; the twelfth, "select",
  turned out never to have had one — the select tool's accessor has always
  drawn the move glyph. A boundary test pins all twelve as removed.
- Folded the per-module bans on a vocabulary this repository never had into
  one repo-wide architecture rule. Test-only change; no production code moved
  and no rule lost a name. Eleven spellings of "ask the canvas for a service or
  a context by name" — `canvas_service_for` with its optional, runtime and
  optional-runtime variants, `resolve_canvas_graph_service`, the four
  context-cache lookups, `tool_context_for_canvas` and `canvas_instance_attrs`
  — were banned a target module at a time, though several of the rules carrying
  them already scanned the whole tree. Every blob in every ref was tokenised:
  not one of the eleven has ever been written anywhere in this repository, in
  any spelling, outside the rule file that bans them and this entry. A ban
  written one module at a time is a ban that can miss the next module, so it is
  repo-wide now. Five rules that carried nothing else are gone into it, one of
  them a call-shape rule the word-anchored ban strictly subsumes, and a sixth
  was renamed: it never had anything to do with `tool_context_for_canvas`, and
  its old title read as an instruction to write the name now banned. The rest
  keep the alternatives that guard something, and the context-cache rule keeps
  its check that the deleted module stays deleted.
  Verified by replaying the whole rule set before and after against a scratch
  copy of the tree, with no failure either way; by pulling every banned
  identifier mechanically out of both versions and confirming not one was lost;
  by planting each of the eleven names in every module an old rule named and
  confirming old and new both fail; by planting each of them in a module no old
  rule named, where `resolve_canvas_graph_service` and `tool_context_for_canvas`
  slip past every old rule and fail the new one; by planting a violation of what
  each of the twenty edited rules still guards and confirming each still fails;
  and, for the twenty-first, by resurrecting the deleted context-cache module.
  The file holds more identifiers with the same history of never having existed.
  They stay: splitting the ghost half out of the rules that carry them would
  break rules that read as one thought.
- Replaced every lambda in the structure-growth action record with the bound
  method it wrapped, finishing a conversion that had stopped at seven of the
  seventeen fields. Internal change only — every field forwarded its
  arguments unchanged, measured by calling each field through the record
  before and after with the same inputs. The ten lambdas that remained were
  load-bearing for the tests alone: nine tests in the structure-build suite
  swap a method on an already-built service, and late binding is what let the
  record see the swap. Those tests now rebuild the record through the same
  production wiring function once their mocks are in place, so each still
  asserts what it asserted before — that the growth path reaches the service
  method of that name with those arguments. The comment that explained which
  half of the record was which is gone with the split it described.
- Merged modules whose only production caller was a single other module into
  that caller. Internal structure only — nothing about how the application
  draws, saves or exports a document changes. The five main-window stylesheet
  sections (window chrome, canvas tabs, scrollbars, form controls and the
  status bar) each lived in their own module, and the only production code
  that read any of them was the module that concatenated them, so they now sit
  in it; the theme test reads all five individually and follows them there.
  The stylesheet the window is given is byte-for-byte the string it was
  before, and the theme test no longer reads the module's own source text to
  prove the sections have left it.
  In the same pass, nine functions in the insert access module that renamed
  another module's function and forwarded their own arguments to it unchanged
  are gone, and their callers now name the function they were always reaching.
  One of those callers had been importing the same function twice, once under
  each name.
- Removed guards that defended against states the code cannot reach, and
  narrowed two that were hiding real failures. Nothing about drawing, saving
  or exporting a document changes when the application is wired correctly —
  but when it is *not*, several operations that used to do nothing quietly now
  fail loudly. Session recovery keeps skipping a document it cannot read; the
  set of failures it treats that way is narrower now, and one it never
  recognised at all is covered (see Fixed). The internal service ports (across
  ten modules), the tool context's ports, the window and 3D-preview
  ports and the main window's status bar were all reached through capability
  probes that returned "missing" and let the caller substitute a silent
  default: a bond that was never sprouted, an arrow that was never added, a
  window that was never raised to the front, a 3D preview whose worker was
  never shut down. All of those were measured to resolve on a real assembled
  canvas and window when the change was made — no test pins the measurement —
  so the probes only ever absorbed wiring mistakes. They now
  raise where the mistake is, instead of producing a document that silently
  lacks what was asked for.
  Two swallows were narrowed rather than removed. A session snapshot that
  cannot be read is still skipped when the file is missing or corrupt, but a
  programming error in that path no longer masquerades as a corrupt document
  and drops unsaved work from the crash-recovery list. A failure to record a
  clean exit on quit is still tolerated when app-data is unwritable — the only
  cause it can have, and one whose consequence is the conservative one of
  offering recovery on the next launch — while anything else surfaces.
  Also folded in: the delete-tool session's port validation and its unwind
  (the session type makes every checked state impossible, while the rollback
  that legitimately leaves a session live still reports itself and is still
  retried), six defensive reads of a dataclass field that always exists (three
  more like them remain where the object handed in is not always that
  dataclass), three membership filters over ids that came from the model they
  were checked against, a CLI subcommand check argparse had already made, a
  "nothing to export" refusal duplicated in two modules, and a marker written
  into an exception's
  dictionary through four layers of indirection that cannot fail.
- Gave duplicated constants and helpers one owner each. This is internal
  housekeeping and changes nothing about how the application behaves. The
  arrow kinds are the part worth naming: the same seven strings were spelled
  out in seven modules besides the schema, so adding a kind to the document
  schema and missing one of the copies would have been silent — the document
  would accept the new kind while a scene, an outline, an attach route or a
  tool went on treating it as something else. All seven now read the schema's
  set, and the four supersets union it instead of relisting the members.
  Folded in the same way: the document-settings allowlist, a second copy of
  `normalize_3d`, a twice-compiled SHA-256 pattern, five one-line `getattr`
  wrappers (dropped in favour of the builtin), and three rollback helpers that
  had been pasted out longhand. Architecture tests fail if the arrow kinds, the
  settings allowlist, the SHA-256 pattern, a second `normalize_3d` or a
  function that only forwards to `getattr` is written again; of the rollback
  helpers only the colour note has a pin.
- Deleting a bond or an atom on the canvas now also deletes the atoms the
  deletion leaves invisible on the sheet. An endpoint or former neighbour that
  ends up with no
  remaining bond disappears with the deletion, in the same undoable step —
  unless a label or an attached charge/radical mark keeps it visible, in which
  case it stays. Erasing the only bond of a two-carbon fragment previously
  kept both atoms behind as invisible orphans; the eraser, the Delete key on a
  hovered bond or atom, and selection deletes — including Cut, which routes
  through the same delete — all clean up their newly bare invisible atoms now,
  and undo restores them together with the deletion. The headless
  `apply-patch` is deliberately not part of this: its `remove_bond` still
  leaves a bare atom, as `docs/AGENT_CLI.md` says it does.
- The source distribution no longer ships the test tree, and the release gate
  now verifies the sdist's contents the way it already verified the wheel.
  Every published sdist carried 300+ `test_*.py` files without `conftest.py`
  and the other support modules the default packaging glob skipped, so the
  shipped tests could never be collected. The wheel — what `pip install
  chemvas` installs — never carried them and is unaffected by the packaging
  change.
- Gave eight more duplicated algorithms one owner each, and deliberately left
  one where it was. Internal housekeeping again; nothing about the application
  behaves differently. The bond-cycle cache is the part worth naming: two
  functions answered "is this bond in a ring?" with identical code and both
  wrote the answer into the same cache, so the rule for when a cached answer
  goes stale was written twice and could have been changed on one side only.
  The survivor is `cached_bond_in_cycle`, which is new on that module.
  Folded the same way: three depth-first reachability walks, the
  capture-and-roll-back scaffold the group and ungroup history commands each
  spelled out twice, the pair of scene-item detach helpers, the eleven-key
  fingerprint that pins a reaction precomplex to the geometry it was built
  from, the ring-fill polygon rebuild the move controller kept a private copy
  of, the scene-item pool reset the preview and hover renderers each spelled
  out, and the atom-state restore the add-atoms and delete-atoms history
  commands each wrote twice. Each merge was checked against the code it
  replaced over the inputs that would expose a difference — random graphs,
  injected rollback failures, deleted scene objects — and none of them changed
  an answer. Architecture tests pin all eight and fail if one of them is
  written a second time; they were checked against the tree from before each
  merge to confirm they report the copies that were really there.

  What did not merge is recorded at both of its sites: the shared tail of the
  atom and bond delete paths was written as a shared helper, measured at 24
  net lines longer than the copies, and reverted. A fourth scene-item pool
  reset stays in `features.selection.handles`, which is in a layer that never
  imports `ui` and so cannot reach the owner, and says so where it sits. Both
  precomplex geometry checks were kept even though the second cannot fail when
  reached through the first, because the other caller reaches it without the
  first.
- The pull-request checklist now asks for one command, `make check`, instead of
  three hand-listed ones. `python -m ruff check .`, `python -m mypy` and a
  narrowed pytest run leave out `ruff format --check` and the `machine.json`
  conformance check, so a contributor could tick every box and still not have
  run the gate. In the same pass: `wheel` left `[build-system].requires`
  (setuptools carries `bdist_wheel` itself, and both build sites go through
  `python -m build`), the CI test job runs pytest directly rather than through
  a coverage wrapper that had no threshold and whose uploaded artifact nothing
  read, and the feature-request template stopped offering MOL export — which
  ships — as its example of a missing feature.
- Removed seventeen `CanvasStyleController` methods with no production caller.
  Setters and getters for text size, selection colour and stroke delta, text
  font, weight, italic and line spacing, and the note box's fill, alpha, border
  and padding were all reachable only from the tests; the panels and context
  bars that change those settings route elsewhere. Nothing on the sheet
  changes.
- Removed six `RDKitAdapter` methods that only the tests called —
  `model_to_rdkit`, `model_to_rdkit_with_map`, `model_to_rdkit_tolerant`,
  `suggest_atom_correspondence`, `model_to_3d_coords` and `model_to_3d` —
  together with the `tab_reactions_suspended` field and the two ports that
  carried it. SMILES insertion, MOL export and the 3D preview reach RDKit by
  other methods that stay.
- The contributing guide no longer restates the architecture discipline in its
  own words. `docs/ARCHITECTURE.md` is the normative text, `CONTRIBUTING.md`
  keeps the worked example, the list of patterns the boundary tests reject, and
  the steps for migrating a feature, and points at the rest.

### Fixed
- Every command that reads a JSON file now reports an oversized number as
  malformed input instead of raising a bare arithmetic error. JSON floats are
  parsed as `Decimal`, which fails in two different places: an exponent it
  cannot represent at all is refused by the constructor, while one inside that
  bound but past the arithmetic context's limit constructs quietly and raises
  the first time it goes through an arithmetic operation. Both failures are
  `ArithmeticError`s and neither is a `ValueError`, and neither was caught: of
  the loader's nine call sites eight guard `ValueError` and its neighbours and
  one does not guard at all, while the range check that rejects an oversized
  coordinate named `OverflowError` — which is `decimal.Overflow`'s sibling
  rather than its parent — around an `abs()` that raises the latter. So every
  headless subcommand that reads a document or a JSON input — `check-layout`,
  `compose-document`, `apply-patch`, `attach-plan`, `generate-precomplex`,
  `render-document` and the `inspect` family among them — exited with a Python
  traceback on some band of oversized numbers while refusing others cleanly,
  and the same values could escape when opening an editable SVG or pasting a
  selection. Both bounds now
  reject the value the way a duplicate key or a `NaN` already was.
- Session recovery no longer aborts the launch on a recorded document holding
  such a number. Recovery runs before the event loop starts and skips documents
  it cannot read; this release narrowed that skip from any exception to
  `OSError` and `ValueError`, which would have turned either arithmetic failure
  into a fatal one. A recorded session is only pruned once a recovery finishes,
  so the failure would have repeated on every launch.
- The headless commands that create a new file — `compose-document`,
  `apply-patch`, `render-document` and the calculation bundle writers — no
  longer close a file descriptor they have already handed away when the write
  fails. `atomic_create_bytes` gives the staging descriptor to `os.fdopen`,
  which closes it on its way out, and the failure path then closed it a second
  time with the resulting `EBADF` swallowed, so nothing surfaced. Had the
  process opened another file in between, that second close would have landed
  on the new file instead. The owner is now unambiguous: the handover has its
  own failure path, the one case where the descriptor is still ours, and
  nothing after it touches the number. Two tests cover the two sides; the
  first fails on the previous code. Saving from the editor goes through a
  different writer and was never affected.
- A failed ungroup now names the operation it was rolling back, instead of
  the opposite one. When a recovery step fails, a note attached to the error
  says which recovery was attempted; the ungroup command had both of its
  directions backwards, reporting "after grouping" when it had been
  ungrouping and "after ungrouping" when undo had put the groups back. The
  wording had been copied from the grouping command, where redo does group
  and undo does ungroup, so it followed the undo/redo slot rather than the
  operation. Only the text changes — no recovery step was added, removed or
  reordered.
- The Korean README's Agent CLI row now lists document composition and the
  layout check next to render, inspect and the hash-gated Graph Patch. Both
  `compose-document` and `check-layout` ship and the English README names them,
  so a reader of `README.ko.md` alone had no way to learn the CLI can build a
  document or report layout collisions without editing one.
- Documentation that was no longer true: `docs/images/README.md` described the
  README hero as a reaction scheme plus several organocatalyst structures,
  while the image in place is the C–P bond cleavage scheme under KOtBu / THF
  from `examples/template2.chemvas`, and it named the wrong capture file and
  regeneration command alongside it.

### Removed
- **The silent zero in the pick-radius accessors.** `atom_pick_radius_for`
  and `bond_pick_radius_for` used to answer `0.0` when the canvas could not
  supply a radius, which is a canvas on which nothing is clickable; both now
  let the failure surface. Like the other guards removed here, this only
  changes what happens when the application is wired wrongly.
- **The capture path's dormant non-strict mode.** `capture_scene_runtime` and
  `capture_atom_primitive_graphics` declared `strict=False`, but all 19 call
  sites in the tree — thirteen in production, six in the tests — pass
  `strict=True`, so the lenient half never ran. Nothing changes today; what
  goes is a mode that, had anything ever selected it, would have swallowed a
  capture failure in silence: `contextlib.suppress(Exception)` around a child
  or geometry read, `continue` past an item whose accessor raised, and
  assignments blanking the parent, stacking-depth, signal-blocking and focus
  port pairs. Each produced a partial snapshot that undo would then restore
  from, with nothing recorded to say a field was missing. The parameter is gone
  from the ten capture-side functions and the strict arm is now
  unconditional. Carrying that removal one step further,
  `_verify_scene_membership` was left forwarding its `strict` to a helper that
  ignores it, and `_direct_scene_remove` and `_direct_scene_add` only ever
  passed it on to that same dead end, so all three lost the parameter; four
  restore-side call sites drop the argument. What
  remains of the restore side keeps its flag — there it is genuinely dynamic,
  strict during a normal restore and best-effort while a rollback is already
  unwinding — so `_item_parent` and `_item_is_attached_to_scene` still take
  `strict=errors is not None`. The scene-item helpers keep the flag for a
  different reason: the rollback inside `create_scene_items_atomically` reads
  the scene leniently, by omitting the argument, so that a scene which can no
  longer answer does not mask the failure already being unwound.
- **Five parameter names their functions never read**, over six removal
  sites — two functions each lose the same session-state parameter.
  `tool_action_key_for_canvas_state` branches on the active tool alone, so
  `active_bond_style` and `mark_kind` go, and the toolbar sync no longer looks
  up the tool settings to supply them. That lookup was the last caller of the
  `tool_settings_for_window` window port, so the port goes as well, together
  with the constructor parameter carrying it into the tool state service and
  the composition-root wiring behind it. `tool_settings_state_for`, the
  canvas-level accessor it wrapped, is untouched and still read directly
  wherever the tool settings are actually needed. `begin_template_insert` and
  `begin_smiles_insert` ignored the session state they were handed and built a
  fresh one; their `cancel_*` siblings do read it and keep theirs.
  `apply_pasted_perspective_for_canvas` took a `projection_anchor_2d` it never
  used, taking the anchor from the canvas rotation state instead — the
  identically named field, and `projection_center_3d`, are both still read. The
  rotation preview's `restore` took the in-flight exception and ignored it; the
  rollback note it feeds is still added by the caller. No behaviour changes.
- **The last three hand-painted icon renderers.** `MainWindowBondIconRenderer`,
  `MainWindowUtilityIconRenderer` and `MainWindowToolIconRenderer` drew the
  toolbar icons until the SVG design set took over, and
  `MainWindowIconCanvasStyle` was the port that fed the bond one. Like the
  arrow renderer retired before them, the cutover dropped every call into the
  three classes but kept constructing them, so a second source of icon geometry
  stayed in the tree with nothing reading it. The modules, their construction,
  their tests, and the twelve icon accessors that no longer had a production
  caller are
  gone, and the modules join the list production code may not import again.
  `main_window_icon_geometry.py` and the two icon fill tokens the renderers
  were the last readers of went with them. No icon changes appearance.
- **Two tools that were never registered.** `TransformTool` and `EditBondTool`
  were complete `Tool` subclasses, but neither name appears in the tool
  registry `ToolController` builds, so no toolbar button, shortcut, or menu
  could ever activate them — only the tests constructed them. Both classes and
  the helpers they were the last caller of are gone:
  `show_orbital_handles_for` (the live rotate handles still come from
  `HandleOverlayService`) and `ToolContext.bond_id_from_event` (the
  identically named hit-testing service method stays, because the right-click
  context menu uses it). Nothing changes on the sheet.
- **Eleven snap-setting accessors with no caller.** `CanvasToolModeController`
  exposed setters and getters for curved-arrow snapping, curved-arrow
  symmetry and orbital-handle snapping, and a setter for the bond snap angle
  (which never had a getter), but no menu,
  toolbar, context bar, or shortcut ever called any of them. Two consequences
  are real, though both were already the state of the shipped application:
  curved-arrow midpoint snapping and orbital rotate-handle angle snapping are
  now permanently off — they defaulted to off and had no interface to turn on —
  and bond-angle snapping stays fixed at 30°, which is what it was set to
  everywhere. The `curved_symmetry` field, which nothing ever read, and the
  unused `TOOL_SETTING_ATTRS` tuple went with them; the four snap fields the
  handle code still reads stayed.
- **Ten `*_access` ports with no production caller.** `rebuild_graphics_for`,
  `scale_qpoints_to_bond_length`, `mark_offset_from_click_for`,
  `visible_label_rect_for_atom_for`, `mark_clearance_for_kind_for`,
  `label_cut_radius_for_atom_for`, `build_selected_structure_payload_for`,
  `selection_signature_for`, `add_benzene_template_for` and
  `bold_bond_width_for` each forwarded to a service the application already
  reaches directly — except `selection_signature_for`, which is a pure
  function, and `scale_qpoints_to_bond_length`, which wraps a domain function
  in Qt point conversion — so the wrapper was a second door nobody used. Two
  scene helpers, `clear_canvas_scene_item_map` and
  `clear_canvas_scene_item_list_map`, lost their only production caller with
  `rebuild_graphics_for` and went too. The live
  `renderer_bold_bond_width_for` — a different function with a similar name —
  is untouched.
- **Six service methods only the tests called.**
  `CanvasGraphService.atom_bond_order_sum`,
  `CanvasGeometryController.ring_for_bond`,
  `DeleteSelectionPlan.has_work`, `MainWindowStatusService.zoom_status_tip`,
  `MainWindowState.reset_canvas_name_counter`, and the
  `_snapshot_canvas_scene` module function are gone. The private helpers and
  neighbours they sat next to — `_ring_items_for_bond`, `has_zoom_label`,
  `_DetachedSceneSnapshot.capture` — are live and stay. The module-level
  `reset_rdkit_export_job_state_for_tests` wrapper went too; it was a second
  name for `RDKitExportJobRegistry.reset_for_tests`, which stays.
- **Exports and members nothing reads.** `compute_identifiers_for` (the access
  wrapper, not the live `compute_identifiers`), `TEXT_STYLE_ATTRS`,
  `CANVAS_TEMPLATE_FIELDS`, `DESIGN_ICON_NAMES`, `HEADLESS_SUBCOMMANDS`,
  `SceneDeleteController._restore_observer_ports`,
  `StructureBuildService.latest_bond_id` and `.viewport_center`, and the
  `hash_bond_width` and `wedge_width_px` fields on `ACS1996Style`. None of the
  ten had a production reader; the two style fields in particular never reached
  the
  renderer, so no drawn bond changes. The similarly named survivors —
  `_try_restore_observer_ports`, `viewport_center_scene_pos_for`,
  `renderer_bold_bond_width_for`, `CANVAS_TEMPLATE_TOOL_FIELDS`,
  `CANVAS_TEMPLATE_TEXT_FIELDS`, `has_design_icon` — are untouched.
- **The QMenu population path in `MainWindowToolRoutingService`.** Nothing in
  the application called `populate_template_menu`, `populate_arrow_menu`, or
  `populate_palette_menu`: the context bar page factories draw the same
  template, arrow, and palette entries directly. Following the cascade to its
  fixed point also retired `add_menu_action`, `palette_icon`,
  `template_entries`, `acs_color_palette`,
  `activate_arrow_type_from_menu`, `activate_arrow_preset_from_menu`, and the
  stranded `build_template_entries`. `apply_color_preset` and
  `apply_ring_fill_preset` stay — the panel toolbar routes through them — as do
  `ARROW_MENU_SPECS`, `ARROW_PRESET_SPECS`, `COLOR_PALETTE_SPECS`,
  `icon_arrow_preview` and `icon_template_preview`.
- **The canvas tab reorder wiring.** Each window holds a single canvas and the
  tab strip is hidden, so `tabMoved` was connected to a handler that discarded
  its arguments. The handler, the closure and parameter that carried it, and
  the `setMovable(True)` call are gone: canvas tabs are no longer marked
  movable. Nothing was reorderable in practice, since the strip is not drawn.
- **Thirty-two names off the public import surface of nine packages.** This
  narrows what `chemvas` offers to importers, so it is an API reduction rather
  than housekeeping: code outside this repository that did
  `from chemvas.features.rendering import DOUBLE_STYLE_SEQUENCE` has to import
  it from `chemvas.features.rendering.bond_style` now. Nothing inside the
  repository did — each was checked against every tracked file with no path or
  extension filter. Thirty-one appeared only in the package root that
  re-exported them and the module that defines them, and those thirty-one stay
  where they are and stay importable from the module named beside each below;
  only the package-level re-export goes. The exception is
  `selected_rotation_atom_ids`, which is not a re-export removal at all: it was
  renamed to
  `selected_atom_ids_with_bond_endpoints` and moved from
  `features.selection.rotation` to `features.selection.hit`, so the old name
  now resolves nowhere.
  Gone from `chemvas.domain.document`: `CALCULATION_INCLUSIONS`,
  `CALCULATION_PLAN_FORMAT`, `CALCULATION_PLAN_VERSION`, `CALCULATION_ROLES`
  and `CalculationEndpointPrecomplex` (all in `.calculation_plan`), and
  `SUPPORTED_FILE_VERSIONS` (in `.state`). From `chemvas.features.rendering`:
  `BOLD_DOUBLE_STYLES`, `BOLD_DOUBLE_STYLE_SEQUENCE`, `DOTTED_DOUBLE_STYLES`,
  `DOTTED_DOUBLE_STYLE_SEQUENCE` and `DOUBLE_STYLE_SEQUENCE` (in
  `.bond_style`), and `DEFAULT_BOLD_OUT_LENGTH_SCALE` (in `.bond_geometry`).
  From `chemvas.features.insertion`: `SmilesPreviewPlan`,
  `SmilesPreviewSnapshot` and `snapshot_smiles_preview_geometry` (in
  `.smiles`), `TemplatePreviewPlan` (in `.template_preview`), and the lazily
  loaded `ring_polygon_points_for_atoms` (in `.ring_occupancy`), which also
  leaves the lazy-export table. From `chemvas.features.selection`:
  `LineStrokePathBuilder` and `PenWidthGetter` (in `.outline`),
  `ROTATION_DRAG_SENSITIVITY` and `RotatePointAroundAxis` (in
  `.rotation_geometry`), and the renamed `selected_rotation_atom_ids`. From
  `chemvas.features.document_composition`: `COMPOSITION_FORMAT`,
  `COMPOSITION_VERSION` and `MAX_BONDS` (in `.service`). From
  `chemvas.features.calculation_bundle`: `PathPrecheck` and `StepReadiness` (in
  `.plan`). From `chemvas.features.document_patch`: `DOCUMENT_PATCH_FORMAT` and
  `DOCUMENT_PATCH_VERSION` (in `.service`). From `chemvas.features.session`:
  `RestorePlan` and `SESSION_SCHEMA_VERSION` (in `.logic`). From
  `chemvas.features.export`: `MM_PER_INCH` (in `.plan`).
  `HoverAction` is a near miss worth naming: it left
  `chemvas.features.hover`'s `__all__`, so `import *` no longer offers it, but
  it is defined in that package root and stays importable by name.
  `normalize_3d` and `SHA256_HEX_RE` are untouched: each has a reader, and each
  was put where it is on purpose. `VALID_ARROW_KINDS` moved the other way and
  is now public — see Added.
- **The `chemvas.ui.canvas_state_lookup` module.** Its two production callers
  were rewritten off it and the module was deleted. Both rewrites tightened
  what they accept: the document-metadata accessor used to build and attach a
  metadata state when the canvas had none and now reads the one the runtime
  state carries, and the scene-runtime snapshot lookup dropped its fallback to
  a public attribute of the same name along with its leading-underscore
  stripping. As with the other guards removed here, a correctly wired canvas
  sees no difference.
- **The unused context-bar segment button.** `segment_button` and the
  `CONTEXT_SEGMENT_STYLE` it painted with had no caller anywhere in the tree;
  no context bar ever drew one.

## [0.4.1] - 2026-08-20

### Fixed
- `chemvas compose-document` crashed with a Python traceback and exit status 1
  on a wrongly typed `bond_length_px` canvas setting — `null`, a list, an
  object, or an integer beyond float range. That one value feeds the
  electronic-mark distance arithmetic before the document rules examine it;
  every other settings key was already refused cleanly. The merged settings are
  now validated by those rules before any value is used, so `bond_length_px` is
  refused the same way, with a `chemvas: error:` message and exit status 2.

## [0.4.0] - 2026-08-17

### Added
- **Public headless document composer**: `chemvas compose-document` compiles a
  strict, bounded Composition v1 manifest into a canonical, reopenable Chemvas
  document and publishes it atomically without replacing an existing output.
- **Deterministic layout diagnostics**: `chemvas check-layout` reports bounded,
  read-only note overlap, note/shape-border collision, and sheet-clipping
  warnings with stable persisted item indices and source hashes.
- **Structured note styles and electronic annotations**: headless composition
  accepts sanitized structured text styles and authoritative formal-charge and
  radical annotations, deriving consistent linked visual marks before
  publication.

### Changed
- The README hero image and example now show `examples/template2.chemvas`
  (the C–P bond cleavage scheme); fixed a title typo in that document
  ("Cleavege" → "Cleavage").
- Restructured `README.md` / `README.ko.md` into a short landing page (identity,
  statement of need, quickstart, capability table, docs index). The detailed
  user documentation moved to `docs/REFERENCE.md` and the headless/agent
  contracts to `docs/AGENT_CLI.md`, both without content changes. The docs-sync
  guards now pin the file-format example and tool hotkeys to `docs/REFERENCE.md`
  and additionally pin the READMEs' prose mention of the current document
  version.
- The CI job that installs RDKit now runs every RDKit-gated test file — the
  two calculation integration modules, the molfile round trips, and the whole
  adapter file — instead of selecting name-prefixed tests inside one file.
  Measured in a no-RDKit environment mirroring the main CI job, 36 tests gate
  on a real RDKit and only 11 carried the selected prefix, so 25 ran in no CI
  job at all. A new guard pins the workflow's file list to the gates in the
  test tree, in both directions. The main job in turn no longer runs the two
  modules whose module-level gate skips every test without RDKit — those runs
  executed zero tests — and the same guard pins that exclusion list too, so a
  file with ungated tests cannot be excluded by mistake.
- Multi-part atom labels now anchor the attachment-side token at the atom and
  reverse their displayed groups when necessary (`CF3` → `F3C`, `OTs` → `TsO`,
  `Ph3P` → `PPh3`). This keeps attached bond lines at full length without
  changing the label stored in the document.
- Document validation now bounds the global `text_font_size` setting to the
  6–96 pt range that interactive editing has always enforced; the reader
  previously accepted any size of 6 pt or larger. No Chemvas-written document
  is affected, since no editing path could store a larger value. *(This entry
  was added after the 0.4.0 release to document a change that shipped in it.)*

### Fixed
- The **Equilibrium** arrow now draws the conventional harpoon pair (⇌): one
  barb per line, both on the outside of the pair, with the forward arrow on
  top. Each line previously carried a full arrow head (⇄), which denotes two
  separate opposing reactions rather than an equilibrium. Documents saved
  earlier re-render with the corrected arrow; the stored file format and the
  arrow's `equilibrium` kind are unchanged.
- External JSON inputs now reject duplicate object keys and non-standard numeric
  constants instead of silently accepting a parser-dependent interpretation.
  This applies consistently to Chemvas documents, Calculation Plans, graph
  patches, precomplex requests, editable SVG metadata, and clipboard payloads.
- Autosave no longer replaces a complete recovery snapshot with a warning-bearing
  partial snapshot, such as one that would omit a temporarily inconsistent
  Calculation Plan. The last good snapshot remains recoverable, and a persistent
  status-bar warning stays visible until a later autosave succeeds cleanly.
- Bold double bonds in rings now thicken inward like bold single bonds, so
  adjacent strips meet in sharp mitred corners instead of leaving a clipped
  corner or white wedge.
- The abbreviation labels `Ts` (tosyl) and `Ac` (acetyl) are also the element
  symbols for tennessine and actinium, and three conversion paths resolved them
  as those elements instead of as abbreviations. All of them now treat the
  labels the way they treat every other abbreviation.
  - MOL export wrote them into the atom block as elements rather than taking
    the RDKit expansion path, so one drawing exported different chemistry to
    `.mol` than to `.xyz`. A molfile whose atom symbol is `Ts` or `Ac` is also
    rejected on import now, instead of being read back as the abbreviation.
  - Molecule Info reported a formula, molecular weight, SMILES, and InChI
    computed from tennessine or actinium: a drawn methyl tosylate came back as
    `CH3OTs` at 323.03 rather than `C8H10O3S` at 186.23. Those identifiers now
    stay blank, as they already did for `Ph`, `Me`, and every other
    abbreviation.
  - SMILES insertion placed an atom the rest of the app then read as the
    abbreviation: typing `C[Ac]` drew what Chemvas treats as an acetyl group.
    A SMILES asking for either element is now refused with a message naming the
    symbol, isotope-qualified forms such as `[227Ac]` included. Every other
    element, and every isotope of one, still imports.
- **Suggest by structure** closed Chemvas when the drawing contained an atom
  RDKit cannot sanitize — a neutral nitrogen still carrying four bonds because
  its charge has not been added yet, a carbon that briefly holds five, and
  similar work-in-progress states. The window disappeared without a message,
  taking every atom correspondence mapped in that dialog with it. The
  suggestion now runs on the connectivity as drawn; the structure's real
  problem is still reported where it always was, by the 3D preview and by
  `.xyz` and calculation-step export.
- **Suggest by structure** also reported every failure as "RDKit found no
  shared substructure beyond what is already mapped" — a chemistry claim about
  the drawing that was false whenever the tool, not the chemistry, was the
  problem. Without RDKit installed the button stayed enabled and gave that
  same answer (the 0.2.0 notes said the button is disabled in that case; it
  never was), an endpoint whose components are all context-only got it too,
  and a substructure search that stopped early discarded an already-computed
  mapping and reported it as no shared substructure — on a symmetric
  host–guest pair, about 4 clicks in 10. Each case now says what happened:
  a missing RDKit names the `chemvas[rdkit]` extra to install, a stopped
  search says to try again, an empty endpoint is named, and only a genuinely
  empty comparison keeps the no-shared-substructure sentence.

### Removed
- **Per-shape arrow icon renderer**: `MainWindowArrowIconRenderer` painted the
  arrow previews, presets, and the width/head controls until the toolbar-icon
  unification moved all of them to the shared SVG design set. That change
  dropped every call into the class but kept constructing it, so a second
  source of arrow icon geometry stayed in the tree and drifted — it still drew
  the equilibrium arrow with two full heads after the canvas moved to harpoons.
  The module, its construction, and its tests are gone, and the module now sits
  on the list production code may not import again. No icon changes appearance.

## [0.3.0] - 2026-08-13

### Changed
- **Current-only document contract**: Chemvas now reads and writes document
  version 7 only, with compact bond arrays and Calculation Plan v2 when a plan
  is present. Earlier document versions and Calculation Plan v1 payloads are
  rejected instead of being upgraded or read through compatibility branches.
- **Current-only precomplex contract**: precomplex generation accepts request
  format v2 with `chemvas-rigid-precomplex-placement/2` only. The frozen v1
  request/profile reproduction path and its partly unverified radius table have
  been removed.
- **Canonical desktop paths**: saved Chemvas drawings use `.chemvas` across
  startup arguments, OS file-open events, File Open, Open Recent, clean-session
  restoration, Save, and Save As; `.svg` and `.mol` remain explicit import
  inputs. Stale unsupported recent/session paths are ignored. Current internal
  crash autosaves can recover their drawing state, but an unsupported original
  path is cleared and the recovered canvas opens unbound and unsaved.

### Removed
- Removed deprecated export facades, history aliases, selection-style wrappers,
  bracket/bold compatibility aliases, and legacy version/profile constants so
  retired contracts cannot silently return.

## [0.2.0] - 2026-08-13

### Added
- **Reviewed precomplex ensembles and document version 6**: Calculation Plan v2
  can persist bounded deterministic rigid-placement candidates for two-component
  reactant and product endpoints, including exact XYZ, environment, contact,
  validation, and generation provenance. `generate-precomplex` creates the
  candidates, `inspect-precomplex` reports them, and `select-precomplex` records
  an explicit reviewer selection. `pack-step` regenerates the ensemble and
  rejects stale or unreproducible selections before publishing a reviewed
  endpoint pair; the coordinates remain initial guesses for downstream quantum
  optimization and scientific review.
- **Context-validated attached `PPh3` alias expansion**: a `PPh3` atom label
  connected to carbon by one ordinary covalent single bond now expands into an
  explicit four-coordinate `[P+](Ph)3` fragment for 3D `.xyz` conversion,
  Molecule Info, and elementary-step geometry. Standalone, metal-coordinate,
  non-single, styled, and explicitly re-annotated contexts fail closed.
- **Structural atom-mapping suggestions**: the Calculation dialog's atom
  correspondence editor gains a **Suggest by structure** button that fills
  unmapped reactant atoms from the maximum common substructure of the included
  reactant and product (RDKit). Bond orders are matched loosely, so atoms whose
  bonds only change order — a typical reaction center such as C-O → C=O — are
  suggested too; only atoms whose connectivity actually breaks or forms are left
  for you. It only fills gaps — it never overwrites a mapping you set, keeps the
  same-element rule, and reuses no product atom. The button is disabled when
  RDKit is unavailable.
- **Atom-id labels on the canvas**: while the Calculation dialog is open, every
  included atom is labelled with its stable Chemvas id on the drawing (reactant
  atoms tinted blue, product atoms orange), so a correspondence-table row can be
  matched to a spot on the structure at a glance. The labels are transient
  overlays that never change the document or selection.
- **Sulfonate and acyl alias labels**: `OTs`, `Ts`, `OMs`, `Ms`, `OTf`, `Tf`,
  `Ns`, `OAc`, and `Ac` now expand into explicit fragments for 3D `.xyz`
  conversion, Molecule Info, and elementary-step geometry, instead of being
  rejected as a single opaque pseudo-atom. `Ns` is the para
  (4-nitrobenzenesulfonyl) isomer.
- **Role-aware endpoint locking in the Calculation dialog**: once a drawn
  component is included as a step's reactant (or product), the same
  component's opposite endpoint is disabled, so a consumed species cannot be
  assigned to both sides by mistake. The lock is role-aware — catalysts and
  spectators stay editable on both endpoints — and only disables the other
  side; it never clears an existing selection, so changing the role back
  restores it.
- **Single-file elementary-step artifact**: `inspect-plan` reports stable
  source-mapping, electronic-state, and component-count blockers, while
  `pack-step` atomically writes one non-overwriting `machine.json` using
  `factory/machine-observation` v1 with a `chemistry/elementary-step` v1 payload.
  The payload inlines source and RDKit provenance, atom correspondence, bond
  changes, and for a qualifying single-component step, exact reactant/product
  XYZ in one reactant atom-identity order with canonical 0-based reaction-center
  indices. Readiness and exact blocking codes live in the common `handoff`
  field; the former step-specific envelope, multi-directory bundle, and separate
  endpoint files are removed.
- **Headless document rendering**: `chemvas render-document` now renders a
  bounded `.chemvas` drawing to a new SVG or PNG through the canonical figure
  exporter without opening a desktop window or loading RDKit. It preserves the
  source, refuses replacement and symlink targets, atomically publishes only a
  complete output, and reports exact source/output hashes plus point/pixel
  dimensions as deterministic JSON.
- **Canvas mapping highlights**: selecting an atom-correspondence row or
  browsing its product choices temporarily marks reactant and product atoms on
  the drawing with distinct R/P colors and line styles. The dialog owns and
  removes these non-selectable overlays without changing the document,
  selection, history, or dirty state.
- **GUI atom correspondence editor**: the Calculation dialog now maps each
  included reactant atom to a same-element product atom by stable Chemvas ID,
  preserves explicit unmapped partial drafts, reports mapped/total readiness,
  and rejects duplicate product assignments before the existing `pack-step`
  gate. Exact atom IDs shared by both endpoints are suggested without inferring
  a mechanism.
- **Agent-safe graph patches**: `chemvas inspect-document` exposes stable atom IDs,
  exact source hashes, and the complete graph without Qt; `chemvas apply-patch`
  dry-runs or atomically publishes a new non-overwriting document after strict
  versioned JSON, document, and Calculation Plan validation. The bounded v1
  operation set edits atoms and bonds without invoking a language model or
  inferring chemistry.
- **macOS application name**: the menu bar now reads **Chemvas** instead of the
  interpreter or script name. Run from source or from a `pip install`, the
  process has no `Info.plist`, so Qt fell back to the basename of `argv[0]` and
  macOS to the process name; Chemvas now supplies `CFBundleName` itself before
  the `QApplication` is built. A real `.app` bundle already names itself and is
  left alone.
- **Menu bar**: standard **File / Edit / View** menus (alongside the existing
  Help menu) expose New Canvas, Open / Open Recent, Save / Save As, exports,
  Undo / Redo, clipboard and selection commands, flips and rotation, zoom
  controls, and the Molecule Info window — with the platform shortcuts shown
  where they apply.
- **Canvas Size dialog**: File ▸ Canvas Size… changes the sheet size and
  orientation of the active document.
- **Eraser tool**: click or drag to erase atoms, bonds, and annotations; one
  drag records a single undo step.
- **MOL import**: File ▸ Open reads MDL Molfiles (`.mol`, V2000) into a new
  untitled document, no RDKit required. Property records are limited to
  `M  CHG` / `M  RAD`, and wedge/hash stereo to single bonds. Malformed or
  unsupported files are rejected with a specific error instead of a
  best-effort guess; nonzero counts-line chiral flags and singlet radical code
  1 are currently rejected rather than silently losing spin/stereo semantics.
- **Copy InChI**: the Molecule Info window now offers the full InChI string
  alongside the existing SMILES and InChIKey copy buttons.
- **Autosave & crash recovery**: open documents are snapshotted to a per-user
  app-data folder every few seconds. After an abnormal exit the next launch
  restores the unsaved work — flagged unsaved with a `●` and a status-bar note —
  while a clean quit reopens whatever files were open, so the last session comes
  back automatically. Snapshots are pruned once a session is restored or closed
  cleanly, and a still-running instance's session is never touched.
- **Open Recent**: the File menu lists recently opened/saved documents (entries
  whose file has disappeared are pruned) with a **Clear Recent Files** action.
- **Unsaved indicator**: a modified document shows a `●` dot on its tab and the
  platform's native modified marker in the window title, cleared on save.
- **Duplicate-open guard**: opening a file that is already open switches to its
  window instead of creating a second, independently-editable copy.

### Changed
- **Canonical Chemvas document extension**: the desktop Open and Save As
  dialogs and startup argument dispatch now advertise and recognize Chemvas
  documents only as `.chemvas`, not the old `.json` filename alias. Rename any
  Chemvas documents that still end in `.json` to `.chemvas` before upgrading;
  JSON request, inspection, patch, and machine-artifact files used by headless
  commands are unaffected.
- **Cited, immutable precomplex radius profile**: new request format v2 requires
  `chemvas-rigid-precomplex-placement/2`, whose complete supported-element
  radius table uses Cordero (2008) Table 2 covalent radii and Alvarez (2013)
  Table 1 van der Waals radii with exact dataset, DOI, selector, and table-hash
  provenance. Frozen request/profile v1 remains byte-reproducible for existing
  documents. Generation, inspection, deterministic regeneration, endpoint-pair
  validation, and `machine.json` now route and report the persisted profile;
  mixed profiles or altered provenance fail closed. The scores remain geometric
  heuristics requiring researcher review and downstream optimization.
- **Canvas atom-id labels now color by mapping state**: while the Calculation
  dialog is open, an atom's id label takes the blue reactant or orange product
  tint only once that atom is actually mapped; every unmapped atom stays gray.
  Mapping progress is visible on the drawing at a glance.
- **Mapping rings removed from the canvas**: the blue/orange rings that framed
  the selected correspondence pair (drawn on row selection and while hovering
  dropdown candidates) are gone — they read as clutter over the structure.
  The mapping-state label colors above carry that information instead.
- **Mapping markers on the canvas lost their R/P letters**: while picking an
  atom correspondence, the rings around the selected reactant and product
  atoms no longer float an "R"/"P" letter beside the atom — the letters sat
  awkwardly over the drawing. Solid blue still means reactant and dashed
  orange still means product.
- **Mapping UI grays out what cannot be mapped**: in the Calculation dialog's
  atom correspondence, a reactant row with no same-element product candidate
  reads muted until the counterpart component joins the product endpoint; a
  product candidate already mapped by another row shows muted in the other
  dropdowns (picking it still just flags the duplicate); and atoms of
  components that sit out of the step entirely now get gray id labels on the
  canvas instead of no label.
- **Locked endpoints in the Calculation dialog look locked**: when including a
  component as the step's reactant (or product) disables its opposite
  endpoint, the locked inclusion and role dropdowns are now visibly muted
  (gray background, faint text) instead of only being unclickable, and both
  carry the explanation tooltip.
- Slimmed the top toolbar down to drawing controls: the Save / Open / New
  Canvas / Molecule Info / Undo / Redo buttons and the file dropdown moved into
  the new menu bar, leaving the tool well, flip/rotate, and the SMILES
  quick-insert field. All keyboard shortcuts are unchanged.
- Copying a selection (`Ctrl+C`) now also places SVG and PDF vector flavors on
  the clipboard next to the PNG, so vector-aware apps (Illustrator, Office)
  paste vectors.
- Unified one-sided Bold double bonds with the ordinary double-bond positioning
  model: right-click now offers **Inward**, **Centered**, and **Outward** without
  dropping the Bold style, and `l` / `c` / `r` preserve it as well.
- Moved the SMILES quick-insert field from the tool-options bar up to the main top
  toolbar, so it stays visible regardless of the active tool. The field stretches to
  fill the space after the drawing and transform controls (up to a
  maximum width so it does not sprawl on wide monitors) and shrinks on narrow windows
  instead of pushing buttons into the overflow menu.
- Renamed the SMILES insert button from **Render** to **Insert**, so its label matches
  what it does — placing the typed structure on the canvas.
- Redrew the **Atom** tool icon as a periodic-table glyph (previously an `A`
  letterform) to signal "choose a specific element" and to keep it visually distinct
  from the **Text** annotation tool's `T`.
- Gave the status-bar zoom **Fit** control a subtle border and hover state so it reads
  as a button rather than plain text, matching the `−` / `+` controls beside it.
- Grouped the pick-one **mode tools** (select, bond, ring, arrow, …) inside a subtle
  painted "well" on the top toolbar, so they read as one set — visually distinct from
  the loose one-shot command buttons beside them (flip and rotate).

### Fixed
- **Colouring a ring that contains a dotted double bond did nothing**: picking a
  colour on a ring — clicking its fill with the colour tool, or recolouring a
  selection that holds the ring but not that bond's own line — failed silently
  when any bond in the ring used the dotted double style. Nothing was recoloured
  and the attempt still consumed a step of undo history. A dotted double bond is
  drawn as two graphics items and recolouring the ring correctly restyles both,
  but an internal check counted the second item as an unrelated object being
  changed and aborted the whole operation. Rings recolour normally now, at any
  bond style.
- **Terminal spam when opening menus under Wayland/WSLg**: Qt's Wayland backend
  prints `This plugin supports grabbing the mouse only for popup windows` to
  the terminal every time a menu opens. The startup stderr filter — previously
  macOS-only — now also runs on Linux and drops this known-harmless line.
- **Molecule Info title hidden behind the header buttons**: unless the window
  was stretched wide, the SMILES/InChI/InChIKey/Export 3D buttons reached over
  the painted "Molecule Info" heading and covered it. The buttons are now sized
  to their labels, which leaves the full title visible at the window's default
  width, and on narrower windows the title and subtitle elide at the button row
  instead of running underneath it.
- **Atom-correspondence dropdown could not be scrolled**: when a structure has
  many same-element atoms, the product-atom dropdown in the Calculation dialog
  showed every candidate in one over-tall popup with no scrollbar, so the lower
  atoms ran off-screen and the mouse wheel had nothing to scroll. The popup is
  now capped to a visible window with a working scrollbar.
- **Crash while using the Calculation dialog with an IME**: clicking a table
  cell in **Calculation ▸ Edit States and Steps...** while an input-method
  composition (e.g. Korean) was active could crash the whole app on Wayland,
  including WSLg. Qt reacts to a composition event by starting or focusing a
  cell editor — for cells hosting the embedded combo boxes it focuses the
  combo before even consulting the edit triggers — and the Wayland text
  input re-delivers the composition event on every such focus change, so
  the two recursed until the stack overflowed. The dialog tables take no
  text input at all: direct cell editing is now disabled and both tables
  ignore composition events outright, for item and widget cells alike.
  Unsaved work from a crashed session was already restored by autosave
  recovery.
- Windows headless document rendering now uses the native Qt platform without
  showing a window, preventing labels from turning into boxes when `offscreen`
  is selected only after the process has started.
- `chemvas --help`, `chemvas -h`, and `chemvas --version` now return root CLI
  metadata without starting Qt; the help identifies desktop startup, supported
  root options, and every dispatched headless subcommand.
- Cleared transient hover indicators before Perspective rotation captures its
  scene snapshot, preventing a false scene-mutation failure at release. Failed
  press, preview, or finalization callbacks are also contained at the PyQt6
  boundary and reported in the status bar instead of aborting the app.
- A left-click that successfully retries an interrupted Perspective rotation
  commit is now consumed instead of immediately starting another rotation;
  button-free mouse movement can no longer extend a stranded drag either.
- Perspective rotation now accepts the expected selection-state republication
  that occurs when a selected ring is restored through its atom graphics, so
  releasing the left mouse button commits instead of reporting a false global
  authority change.

### Removed
- **Painted "well" behind the modal tool buttons**: the top toolbar no longer
  draws the inset tray that grouped the pick-one mode tools apart from the
  flip/rotate command buttons. The decoration read poorly in practice, so the
  toolbar is back to a flat bar; buttons, actions, and shortcuts are unchanged.
- **Single-species `pack` command**: the Calculation Bundle v1 directory export
  (`source.chemvas`, `structure.mol`, `geometry.xyz`, `atom_map.json`,
  `manifest.json`) had no remaining consumer. Machine handoff of geometries now
  happens exclusively through the elementary-step `machine.json` written by
  `pack-step`; `inspect` remains the headless structure inventory.

## [0.1.0] - 2026-07-13

### Added
- 2D drawing canvas: bonds (single/double/triple, bold, wedge, hash) with 30° angle
  snapping and a consistent default bond length.
- Ring and conformer templates (benzene, cycloalkanes, chair/boat) with live
  preview and click-to-insert.
- Arrows: reaction, equilibrium, resonance, curved, and dashed, with adjustable
  width and head scale.
- Bracket annotations (square/round/curly) plus dagger (`†`) and double dagger (`‡`)
  objects.
- Atom labels with charges, radicals, and common alias labels
  (`Me`, `Et`, `OH`, `Ph`, `OMe`, `Boc`, `CO2Me`, `t-Bu`, `i-Pr`).
- Free **Text** annotation tool (`T`), separate from the **Atom** tool (`A`): place
  captions/labels independent of the molecule graph, edited inline on the canvas.
  Its option bar offers size, bold/italic, super-/subscript, and left/center/right
  alignment, and the toolbar Text button has a font-family dropdown; text color is set
  with the existing Color tool. Rich formatting is preserved in `.chemvas` documents
  and figure exports.
- SMILES import with cursor preview and click-to-place (requires RDKit).
- Molecule Info window with interactive 3D preview and molecular formula/weight
  (requires RDKit).
- Canonical SMILES, InChI, and InChIKey computation for the current structure;
  the Molecule Info window gained **Copy SMILES** / **Copy InChIKey** buttons that
  place the value on the clipboard (requires RDKit).
- **Export MOL** (File menu): write the **selected** structure to an MDL Molfile
  (`.mol`, V2000), preserving 2D coordinates, bond orders, and wedge/hash stereo.
  Plain-element
  structures need no RDKit; abbreviation labels (`Ph`, `CF3`, `tBu`, …) are expanded
  into explicit atoms via RDKit when it is installed.
- Figure export to SVG / PDF / PNG / TIFF with outlined glyphs and deterministic
  physical sizing (bond-length or 84/174 mm column fit).
- 2D→3D `.xyz` export of the current molecule or atom/bond selection, carrying
  charges/radicals and wedge/hash stereo (requires RDKit).
- Editing: select/move, horizontal & vertical flip, perspective rotation, and
  delta-based undo/redo.
- ChemDraw-compatible keyboard shortcut subset: atom/bond hover hotkeys
  (labels, sprouts incl. gem-dimethyl `9`, dashed `d`/`Shift+D` and double-bond
  position `l`/`c`/`r` bond styles), generic tool hotkeys (`Shift+T` brackets,
  `Shift+G` orbitals, `Shift+E` chemical symbols), selection rotate/nudge via
  `Alt`/`Shift`+arrows (also moves/rotates selected arrows, notes, brackets,
  orbitals, and shapes), view keys `F5`–`F8`, and `Ctrl+X` cut.
- **Select All** (`Ctrl+A`): selects every object on the canvas (structures,
  arrows, brackets, shapes, orbitals, marks, and text notes) and switches to the
  Select tool.
- **Group / Ungroup** (`Ctrl+G` / `Ctrl+Shift+G`): ChemDraw-style object groups.
  A selected group is outlined by a single dashed bounding box, and clicking
  anywhere inside the box drags the whole group. Selecting any member (click,
  shift-click, or marquee) extends the selection to
  the whole group so grouped fragments, arrows, and annotations move and delete
  together. Grouping is undoable, absorbs overlapping groups, and group
  membership is persisted in `.chemvas` documents (file format version 3;
  older files still load).
- `.chemvas` JSON document save/load (`{"type":"chemvas","version":4,...}`;
  older version 1–3 files still load).
- ACS 1996 default style and color palette.
- **Application icon and OS identity**: a benzene-hexagon app icon in the window,
  Dock, and taskbar, plus the application name and version reported to the OS.
- **About Chemvas** dialog, reached from a **Help** menu (the native application
  menu on macOS): shows the version, MIT license, RDKit availability, and the
  Qt/Python versions in use.
- Desktop packaging: a PyInstaller spec, a macOS `.app` that registers the
  `.chemvas` document type (double-clicking a file opens it in Chemvas), and a
  Linux `.desktop` entry with an `application/x-chemvas` MIME type.

[Unreleased]: https://github.com/dhsohn/Chemvas/compare/v0.36.0...HEAD
[0.36.0]: https://github.com/dhsohn/Chemvas/compare/v0.35.1...v0.36.0
[0.35.1]: https://github.com/dhsohn/Chemvas/compare/v0.35.0...v0.35.1
[0.35.0]: https://github.com/dhsohn/Chemvas/compare/v0.34.0...v0.35.0
[0.34.0]: https://github.com/dhsohn/Chemvas/compare/v0.33.1...v0.34.0
[0.33.1]: https://github.com/dhsohn/Chemvas/compare/v0.33.0...v0.33.1
[0.33.0]: https://github.com/dhsohn/Chemvas/compare/v0.32.0...v0.33.0
[0.32.0]: https://github.com/dhsohn/Chemvas/compare/v0.31.8...v0.32.0
[0.31.8]: https://github.com/dhsohn/Chemvas/compare/v0.31.7...v0.31.8
[0.31.7]: https://github.com/dhsohn/Chemvas/compare/v0.31.6...v0.31.7
[0.31.6]: https://github.com/dhsohn/Chemvas/compare/v0.31.5...v0.31.6
[0.31.5]: https://github.com/dhsohn/Chemvas/compare/v0.31.4...v0.31.5
[0.31.4]: https://github.com/dhsohn/Chemvas/compare/v0.31.3...v0.31.4
[0.31.3]: https://github.com/dhsohn/Chemvas/compare/v0.31.2...v0.31.3
[0.31.2]: https://github.com/dhsohn/Chemvas/compare/v0.31.1...v0.31.2
[0.31.1]: https://github.com/dhsohn/Chemvas/compare/v0.31.0...v0.31.1
[0.31.0]: https://github.com/dhsohn/Chemvas/compare/v0.30.1...v0.31.0
[0.30.1]: https://github.com/dhsohn/Chemvas/compare/v0.30.0...v0.30.1
[0.30.0]: https://github.com/dhsohn/Chemvas/compare/v0.29.1...v0.30.0
[0.29.1]: https://github.com/dhsohn/Chemvas/compare/v0.29.0...v0.29.1
[0.29.0]: https://github.com/dhsohn/Chemvas/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/dhsohn/Chemvas/compare/v0.27.1...v0.28.0
[0.25.0]: https://github.com/dhsohn/Chemvas/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/dhsohn/Chemvas/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/dhsohn/Chemvas/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/dhsohn/Chemvas/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/dhsohn/Chemvas/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/dhsohn/Chemvas/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/dhsohn/Chemvas/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/dhsohn/Chemvas/compare/v0.17.1...v0.18.0
[0.17.1]: https://github.com/dhsohn/Chemvas/compare/v0.17.0...v0.17.1
[0.17.0]: https://github.com/dhsohn/Chemvas/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/dhsohn/Chemvas/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/dhsohn/Chemvas/compare/v0.14.1...v0.15.0
[0.14.1]: https://github.com/dhsohn/Chemvas/compare/v0.14.0...v0.14.1
[0.14.0]: https://github.com/dhsohn/Chemvas/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/dhsohn/Chemvas/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/dhsohn/Chemvas/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/dhsohn/Chemvas/compare/v0.10.2...v0.11.0
[0.10.2]: https://github.com/dhsohn/Chemvas/compare/v0.10.1...v0.10.2
[0.10.1]: https://github.com/dhsohn/Chemvas/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/dhsohn/Chemvas/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/dhsohn/Chemvas/compare/v0.8.4...v0.9.0
[0.8.4]: https://github.com/dhsohn/Chemvas/compare/v0.8.3...v0.8.4
[0.8.3]: https://github.com/dhsohn/Chemvas/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/dhsohn/Chemvas/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/dhsohn/Chemvas/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/dhsohn/Chemvas/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/dhsohn/Chemvas/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/dhsohn/Chemvas/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/dhsohn/Chemvas/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/dhsohn/Chemvas/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/dhsohn/Chemvas/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/dhsohn/Chemvas/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/dhsohn/Chemvas/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/dhsohn/Chemvas/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/dhsohn/Chemvas/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/dhsohn/Chemvas/releases/tag/v0.1.0

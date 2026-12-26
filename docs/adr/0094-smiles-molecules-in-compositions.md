# ADR 0094: SMILES molecules in compositions

- Status: Accepted
- Date: 2026-12-24
- Partly supersedes: [ADR 0055](0055-retire-rdkit-chemistry-provider.md) (CLI composition only)

## Problem

`compose-document` required `x` and `y` for every atom. A script that wanted
a drawing of a known molecule had to compute its own 2D coordinates, choose
wedges and decide which labels carry hydrogens. Mistakes in any of these
produced a valid document that showed the wrong molecule.

ADR 0055 removed SMILES insertion and the optional RDKit backend from the
product. ADR 0075 brought RDKit back as a declared runtime dependency for one
CLI path, graph-only CDXML depiction in `render-document`, loaded only when
that path runs.

## Decision

1. **Contract.** Composition version 3 accepts everything version 2 accepts
   and adds a root field `molecules`. Each entry is
   `{"smiles": "...", "x": <number>, "y": <number>}`, where `x` and `y` give
   the centre of the bounding box of that molecule's atom coordinates. Both
   are given or both omitted, and either every entry gives a position or none
   does. Without positions the molecules are laid out left to right in input
   order on the `y = 0` midline, centred on `x = 0`, with a clear gap of two
   bond lengths between their estimated edges, labels included. The estimate
   uses letter widths in bond lengths, as the label font follows the bond
   length, so the feature stays free of Qt. Unknown keys are rejected. When
   `molecules` is non-empty, `atoms` and `bonds` may be omitted. Versions 1
   and 2 reject `molecules` with "molecules requires composition version 3"
   and otherwise behave as before.

2. **Ids.** Molecule atoms follow the explicit atoms, molecule by molecule, in
   SMILES input atom order with contiguous ids. Molecule bonds follow the
   explicit bonds. Explicit bonds cannot reach molecule atoms. `MAX_ATOMS` and
   `MAX_BONDS` apply to the totals. A composition holds at most 64 molecules,
   a SMILES string at most 1,000 characters and a molecule at most 1,000
   atoms; the count and length are checked before RDKit runs.

3. **Ownership.**
   [`chemvas.features.smiles_depiction`](../../app/chemvas/features/smiles_depiction.py)
   is the one Qt-free module that turns SMILES into drawing data and checks
   drawings against SMILES. It imports RDKit inside its functions, so neither
   the desktop start-up path nor a composition without `molecules` loads it.
   [The composition service](../../app/chemvas/features/document_composition/service.py)
   validates entries, places molecules and assigns ids. The
   [`compose-document` wrapper](../../app/chemvas/bootstrap/document_composition.py)
   supplies the layout scorer and checks the written bytes again.

4. **Depiction.** Bonds are Kekulé orders 1, 2 and 3, scaled to
   `settings.bond_length_px`. Wedge and hash bonds start at the stereocentre,
   which is the bond's `a` atom; the renderer draws the narrow end there
   (`wedge_triangle_from_segment` and `hash_segments_from_segment`). The
   canvas stores RDKit's `y` negated because its `y` axis points down, and
   wedges are chosen on the oriented RDKit coordinates, so the picture and
   the wedges describe the same molecule. Undefined stereocentres and double
   bonds are drawn plainly. Heteroatom labels carry their hydrogens (`NH2`,
   `OH`) and keep `explicit_label` false, so the renderer turns them (`H2N`)
   and anchors the element instead of centring the label over the bond. A
   carbon is an unlabelled vertex unless it is isolated (`CH4`), terminal and
   charged or radical, carries a hydrogen count a reader would not infer, or
   is isotopic. Charges and radicals become the existing attached marks.
   Isotopes use the existing single-symbol isotope label; an isotopic atom
   whose label would hide hydrogens, such as `[15NH2]`, is rejected.
   Documents accept the labels `OH`, `NH2` and `SH` only for neutral groups
   on one single bond (`alias_attachment_error`). A charged, radical or
   double-bonded terminal group is therefore written hydrogens first (`H2N`,
   `HO`), which the renderer turns to face the bond. Between two or more
   bonds that spelling covers a bond, so such an atom, as in
   `C1CC[NH2+]CC1`, is rejected.
   Disconnected fragments of one entry, such as the ions of a salt, are set
   in a row 1.5 bond lengths apart, labels included.

5. **Candidates.** Each molecule has a fixed, ordered set of candidate
   drawings: CoordGen, RDKit's own layout and RDKit's layout with ring
   templates, each straightened and then shown as laid out, mirrored left to
   right, mirrored top to bottom and rotated by 180 degrees. Duplicates and
   candidates that fail the correctness check are dropped. The wrapper builds
   an offscreen scene for each candidate, spaces its marks as the written
   document will, and counts warnings with `check_scene_layout`, ignoring
   `outside-sheet`. The fewest warnings win. Equal counts are compared again
   with the candidate's coordinates contracted to 0.8 around its centre while
   labels keep their size, which turns near misses into overlaps. Remaining
   ties keep the candidate order. A candidate with no warnings in both checks
   ends the search. If every candidate has a warning at full size, the same
   layouts turned by 90 degrees either way are compared as well, and one of
   them is used only if it has fewer warnings. In methylenediphosphonic acid
   the two inner `OH` labels meet in every upright drawing and are clear of
   each other in a turned one. For sitagliptin, CoordGen places the ortho fluorine one
   bond length from the amine nitrogen; both checks give it no warning at full
   size, and the contracted check prefers RDKit's layout, where the nearest
   fluorine is three bond lengths away.

6. **Correctness gate.** After the final atoms, bonds and marks are built,
   each molecule is rebuilt from drawn data only: label text including
   hydrogens, charges and radicals read back from the marks, isotope labels,
   bond orders, wedge and hash styles and 2D coordinates. Stereo comes from
   the styles and coordinates, never from the parsed input. The canonical
   isomeric SMILES of the rebuilt molecule must equal that of the input,
   with only the stereo listed in the report's `unspecified_stereo` treated
   as free. Each cis/trans is also read from the coordinates and compared bond
   by bond, because the SMILES marks of conjugated double bonds can hide a
   difference in a ring. A double bond whose end has both substituents on one
   side counts as a mismatch. The wrapper repeats the check on the CDXML it is
   about to write, once with the stored coordinates and once with the positions
   the renderer paints, because it can turn crowded branches out of a ring.
   A mismatch exits with status 2 and writes nothing.

7. **Rejections.** Empty or unparsable SMILES, whitespace and CXSMILES
   extensions, atom-map numbers, dummy and query atoms, bonds other than
   single, double, triple and aromatic, non-tetrahedral atom stereo, allene and
   cumulene stereo (`CC=[C@]=CC` and `F/C=C=C=C/F`), axial stereo across a ring
   and its exocyclic double bond (`C/C=C1\CC[C@H](C)CC1`; RDKit would drop all
   three silently) and enhanced stereo groups are rejected before anything is written. So are actinium and
   tennessine without an isotope, because documents read the labels `Ac` and
   `Ts` as acetyl and tosyl. RDKit log
   output is blocked so that it does not reach stderr.

8. **Report.** When a composition contains `molecules`, the success report
   lists each entry's index, SMILES, first atom id, atom count, atom-coordinate
   bounds after placement and `unspecified_stereo`: the atom ids of undefined
   stereocentres and the atom-id pairs of undefined stereo double bonds. A
   plain double bond in the drawing looks like one isomer, so these pairs are
   reported.

The desktop app gains no SMILES field, and Chemvas still does not export
SMILES or read structure meaning from drawings outside this gate.

## Verification and limits

[The molecule tests](../../tests/test_document_composition_molecules.py) cover
version gating, id order with explicit atoms, given and row placement, the
bond-length override, entry and size errors, a corpus round trip (penicillin
G, sitagliptin, cholesterol, E and Z alkenes, a zwitterion, nitro, a sulfone,
a salt, a radical, a carbon-13 label, an alkyne and nitrile, a spiro compound,
camphor, methane and a deuterated alcohol), CIP labels of the drawn molecules
read through an independent MDL molfile (sitagliptin R, alanine S, penicillin
G and cholesterol), E and Z geometry, mutations the gate must reject (flipped
wedge, reversed wedge, mirrored drawing, removed hydrogen, changed bond order,
removed charge), hydrogens-first spelling of reserved group labels and the
rejection of a ring ammonium, CLI failures that write no file and print one stderr line,
identical output for repeated runs, unchanged version 2 output under version 3,
and that RDKit stays unloaded for start-up and for compositions without
`molecules`. [The package tests](../../tests/test_package_dependencies.py)
allow RDKit imports only from the two depiction modules.

- Secondary ammonium, oxonium and sulfonium centres inside a chain or ring
  cannot be composed from SMILES yet; they need explicit atoms.
- The layout checker judges overlaps, not chemistry conventions. Bridged
  bicycles such as camphor can still be drawn with crowded bridges, and the
  hydrogen of a label such as `NH` on an atom with three bonds can cover part
  of one of them.
- Candidate choice depends on the measured fonts. The same input gives the
  same output on the same installation, not necessarily across platforms.
- Scoring builds up to two offscreen scenes per candidate; entries with the
  same SMILES share one search. On the development
  machine, sitagliptin took about 0.5 s of CPU time once RDKit and Qt were
  loaded.
- Equality of canonical SMILES is RDKit's notion of identity. Atropisomer
  stereo, which plain SMILES cannot state, is neither drawn nor checked.

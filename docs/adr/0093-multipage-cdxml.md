# ADR 0093: Edit multipage CDXML one page at a time

- Status: Accepted
- Date: 2026-12-23
- Extends: [ADR 0058](0058-desktop-cdxml-documents.md)

## Problem

[ADR 0058](0058-desktop-cdxml-documents.md) limits native editing to single-page
documents and rejects multiple pages before the canvas is replaced. The README
listed multipage CDXML as unsupported input, and the single-page reader still
refuses it ([test](../../tests/test_cdxml_pages.py)). A researcher with a
multipage file therefore had no way to edit one page and keep the others. The
record does not show why ADR 0058 stopped at refusal.

## Decision

The single-page contract stays as it is. A page is made editable by turning it
into a standalone single-page document, and the edited result is merged back into
a new multipage file.

- [`features/cdxml_pages.py`](../../app/chemvas/features/cdxml_pages.py) owns the
  byte-level rules and is Qt-free. `split_pages` returns one standalone native
  document per page, each carrying the shared root attributes and resources.
  `replace_page` puts an edited page back by zero-based index. It requires the
  same page ID, unchanged root settings, shared objects and existing font and
  color entries, and merges only appended fonts and colors. Added IDs that
  collide with another page are renumbered only in attributes it understands, and
  anything else is refused. Pages may not reference each other. Nothing is
  returned unless the merged document validates.
- [`features/cdxml_page_files.py`](../../app/chemvas/features/cdxml_page_files.py)
  owns file handling, also Qt-free: bounded reads, create-only writes (`xb`, so
  an existing file or symlink is never touched, with cleanup of a partial file),
  and the suggested names. The source file is only read.
- [`ui/window`](../../app/chemvas/ui/window/main_window_cdxml_pages_actions.py)
  owns the dialogs: **File ▸ Multipage CDXML ▸ Extract Page and Edit…** and
  **Replace Page from Edited File…**, and an offer to extract when Open targets a
  multipage file. Both actions write new files, never the source.
- [`examples/cdxml_pages.py`](../../examples/cdxml_pages.py) exposes `list`,
  `extract` and `replace` for scripts. `replace` requires the source SHA-256,
  checks that no other page changed, and refuses existing output paths.

The extracted root carries `ChemvasPageSource` with the original byte digest and one-based page number. Replacement checks and removes this attribute before merging and verifies the result can be split again. This prevents accidental replacement from the wrong page or an older source.

Snapshot comments are not carried in either direction, because a Chemvas
snapshot is bound to the bytes of one single-page file. Resizing an extracted
page updates its native bounds around the same drawing origin. Older versions
stored that resize only in the snapshot. When native bounds still match the
original page, replacement can recover the size from a valid snapshot bound
to the edited XML and the same source page. Standalone document saves keep
their original native page bounds.

Limits are 1000 pages, a nesting depth of 256 and the document byte limit,
with splitting bounded to twice that limit because shared resources are copied
into every page.

## Verification and limits

[Page tests](../../tests/test_cdxml_pages.py) cover standalone splitting, an
unedited page round trip, an edited round trip that keeps sibling pages and
renumbers collisions, font and color merging, refused edits (changed shared
colors, fonts, root settings or objects, foreign references, a second page),
page identity, index checks, unsafe or malformed documents and the size limits.
[Example tests](../../tests/test_cdxml_pages_example.py) run the script's list,
extract, edit and replace flow, a stale digest, existing outputs, an
out-of-range page and invalid input.

These tests do not drive the dialogs. They do not show how ChemDraw reads a
merged file, and the merged file is re-serialized rather than patched byte for
byte. Chemvas still has no multipage editing session or tabs: pages are not
added, removed or reordered, the source is never updated in place, and binary
CDX stays unsupported.

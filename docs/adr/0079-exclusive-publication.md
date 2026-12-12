# ADR 0079: Publish staged files with an exclusive atomic rename when hardlinks fail

- Status: Accepted
- Date: 2026-12-12

## Problem

`atomic_create_bytes` publishes a fully staged file by hardlinking it onto the
output path: `os.link` fails with EEXIST when the destination exists and never
replaces it, which is exactly the create-without-replace contract the save
paths promise. Some filesystems refuse hardlinks outright and fail `os.link`
with ENOTSUP/EOPNOTSUPP, ENOSYS, or EPERM (or Windows error 1 or 50): network
shares, some container volumes, and FAT-family volumes are the common cases.
Before this decision those failures surfaced as raw OS errors and the CLI
could not publish new files on such filesystems.

## Decision

Publication keeps `os.link` as the primary primitive. When `os.link` fails
with one of the errors above, the staged file is published with an exclusive
atomic rename from `chemvas/core/exclusive_rename.py`:

- Darwin: `renamex_np` with `RENAME_EXCL`.
- Linux: `renameat2` with `RENAME_NOREPLACE`.
- Windows: `os.rename`, which fails when the destination exists.

Darwin and Linux reach libc through `ctypes.CDLL(None, use_errno=True)`;
Windows does not use ctypes.

Both paths map `FileExistsError` to the same
`ValueError("output path already exists: <path>")`. A missing libc symbol or
unsupported platform raises `OSError(ENOTSUP)` before publication.

If both operations are unsupported, Chemvas reports the destination and
suggests creating the file on another volume and copying it afterward.
The diagnostic preserves the error number. Other errors, including permission
denied during rename, pass through. A plain rename after an existence check
could overwrite a concurrent writer. Writing directly to a new, exclusively
opened file could expose partial output.

## Publication, fsync, and staging

- The staging file is fsynced before publication. The parent directory is
  fsynced after publication on a best-effort basis: it is skipped where the
  directory cannot be opened (notably Windows), and fsync errors are ignored,
  so a failed directory sync never turns a committed publication into a failure.
- Staging is removed on any failure before publication, also best-effort. After
  a successful hardlink the staging name is unlinked (best-effort). A successful
  rename consumes the staging name. Unlinking it again could delete a new file.

## Verification and limits

[tests/test_core_document_io.py](../../tests/test_core_document_io.py) forces
only `os.link` to fail and runs the host's real rename primitive for success and
collision (contents kept), fakes an absent libc symbol for the safe failure,
and simulates both `os.link` and the exclusive rename as ENOTSUP to assert the
diagnostic, errno and destination, no staging left, and an existing destination
untouched. Other rename errors are asserted to pass through.
[tests/test_atomic_output_paths.py](../../tests/test_atomic_output_paths.py)
covers the hardlink collision, symlink, and error reporting.

On macOS, an exFAT disk image rejected both operations with error 45
(`ENOTSUP`). The CLI named the target and suggested another volume. No staging
file remained. Testing did not include Windows FAT volumes or network shares.

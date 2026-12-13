from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import stat
import sys

import pytest
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.core import document_io
from chemvas.core.document_io import (
    atomic_create_bytes,
    atomic_write_text,
    atomic_write_via_temp,
)
from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.features.document_composition import compose_document_state
from tests.document_file_helpers import read_document, write_document


@pytest.fixture(scope="module", autouse=True)
def application():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def _state():
    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [{"id": 0, "element": "O", "x": 0, "y": 0}],
            "bonds": [],
        }
    )


def _write(kind, path):
    if kind == "text":
        atomic_write_text(path, "new text")
    elif kind == "create":
        atomic_create_bytes(path, b"new bytes")
    elif kind == "save":
        document = write_document(path, _state(), CANVAS_FILE_VERSION)
        assert document.source_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
        assert read_document(path).state == json.loads(json.dumps(document.state))
    else:
        with offscreen_canvas(_state(), command="atomic-output-test") as (_, service):
            if kind == "mol":
                service.export_mol(str(path))
            else:
                service.export_figure(str(path), fmt=kind, scope="sheet")


@pytest.mark.skipif(os.name != "posix", reason="POSIX byte filename semantics")
@pytest.mark.parametrize("kind", ["save", "create", "mol", "svg", "png", "pdf"])
@pytest.mark.parametrize("basename", ["korean", "ascii"])
def test_full_length_multibyte_basename_is_usable(tmp_path, kind, basename):
    # 80 Korean syllables + extension fits a 255-byte filesystem component.
    suffix = ".cdxml" if kind == "save" else "." + kind
    prefix = "가" * 80 if basename == "korean" else "a" * (255 - len(suffix))
    path = tmp_path / (prefix + suffix)
    assert len(os.fsencode(path.name)) <= os.pathconf(tmp_path, "PC_NAME_MAX")
    _write(kind, path)
    assert path.stat().st_size > 0
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(
    sys.platform != "linux", reason="Linux/WSL filesystem permits non-UTF-8 byte names"
)
@pytest.mark.parametrize("kind", ["svg", "png", "pdf"])
@pytest.mark.parametrize("existing", [False, True])
def test_qt_export_to_surrogate_basename_writes_exact_requested_file(
    tmp_path, kind, existing
):
    path = tmp_path / os.fsdecode(b"figure\xe9." + kind.encode())
    if existing:
        path.write_bytes(b"previous figure")
    _write(kind, path)
    data = path.read_bytes()
    assert len(data) > 100
    assert data != b"previous figure"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(
    sys.platform != "linux", reason="Linux/WSL filesystem permits non-UTF-8 byte names"
)
@pytest.mark.parametrize("kind", ["svg", "png", "pdf"])
@pytest.mark.parametrize("via_link", [False, True])
def test_qt_export_rejects_surrogate_parent_before_render(
    tmp_path, monkeypatch, kind, via_link
):
    parent = tmp_path / os.fsdecode(b"folder\xe9")
    parent.mkdir()
    # If Qt silently rewrites the path, this is where the output would land.
    lookalike = tmp_path / "folder\ufffd"
    lookalike.mkdir()
    target = parent / ("figure." + kind)
    target.write_bytes(b"original")
    path = tmp_path / ("link." + kind) if via_link else target
    if via_link:
        path.symlink_to(target)
    monkeypatch.setattr(
        "chemvas.ui.export.figure_export_service.render_export_plan",
        lambda *a, **kw: pytest.fail("unsafe filename reached Qt renderer"),
    )
    with pytest.raises(ValueError, match="UTF-8"):
        _write(kind, path)
    assert target.read_bytes() == b"original"
    assert list(parent.iterdir()) == [target]
    assert not list(lookalike.iterdir())
    if via_link:
        assert path.is_symlink()


@pytest.mark.skipif(os.name != "posix", reason="POSIX link and permission semantics")
@pytest.mark.parametrize("kind", ["save", "mol", "svg", "png", "pdf"])
@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_exports_preserve_link_identity_and_target_mode(tmp_path, kind, link_kind):
    target = tmp_path / "original"
    target.write_bytes(b"original bytes")
    target.chmod(0o640)
    link = tmp_path / ("export." + kind)
    if link_kind == "symlink":
        link.symlink_to(target.name)
        _write(kind, link)
        assert link.is_symlink()
        assert target.read_bytes() != b"original bytes"
        assert target.read_bytes() == link.read_bytes()
        assert stat.S_IMODE(target.stat().st_mode) == 0o640
    else:
        os.link(target, link)
        with pytest.raises(OSError, match="hard link") as failure:
            _write(kind, link)
        if kind == "xyz":
            assert f"[Errno {errno.EMLINK}]" in str(failure.value)
            assert str(link) in str(failure.value)
        else:
            assert failure.value.errno == errno.EMLINK
            assert failure.value.filename == str(link)
        assert target.read_bytes() == link.read_bytes() == b"original bytes"
        assert os.path.samefile(target, link)
    assert set(tmp_path.iterdir()) == {target, link}


@pytest.mark.parametrize("kind", ["text", "create"])
@pytest.mark.parametrize("phase", ["temp", "flush", "publish"])
def test_filesystem_error_identifies_user_output_not_private_staging(
    tmp_path, monkeypatch, kind, phase
):
    path = tmp_path / "requested.output"
    if kind == "text":
        path.write_bytes(b"original")
    function = {
        ("text", "temp"): "tempfile.NamedTemporaryFile",
        ("create", "temp"): "tempfile.mkstemp",
        ("text", "flush"): "os.fsync",
        ("create", "flush"): "os.fsync",
        ("text", "publish"): "pathlib.Path.replace",
        ("create", "publish"): "os.link",
    }[kind, phase]

    def fail(*a, **kw):
        raise OSError(
            errno.ENOSPC, "No space left on device", "/private/.hidden-staging"
        )

    monkeypatch.setattr(function, fail)
    with pytest.raises(OSError) as failure:
        _write(kind, path)
    assert failure.value.errno == errno.ENOSPC
    assert failure.value.filename == str(path)
    assert "hidden-staging" not in str(failure.value)
    assert "requested.output" in str(failure.value)
    assert path.read_bytes() == b"original" if kind == "text" else not path.exists()
    assert list(tmp_path.iterdir()) == ([path] if kind == "text" else [])


@pytest.mark.parametrize("kind", ["svg", "png", "pdf"])
def test_silent_empty_renderer_does_not_replace_existing_output(
    tmp_path, monkeypatch, kind
):
    path = tmp_path / ("figure." + kind)
    path.write_bytes(b"original")
    monkeypatch.setattr(
        "chemvas.ui.export.figure_export_service.render_export_plan",
        lambda *a, **kw: None,
    )
    with pytest.raises(ValueError, match="empty|produce"):
        _write(kind, path)
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("kind", ["text", "create"])
def test_generic_writer_can_intentionally_publish_empty_bytes(tmp_path, kind):
    path = tmp_path / "empty"
    if kind == "text":
        atomic_write_text(path, "")
    else:
        atomic_create_bytes(path, b"")
    assert path.read_bytes() == b""


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlinks")
@pytest.mark.parametrize("dangling", [False, True])
def test_atomic_create_does_not_follow_or_replace_existing_symlink(tmp_path, dangling):
    target = tmp_path / "target"
    if not dangling:
        target.write_bytes(b"original")
    link = tmp_path / "requested"
    link.symlink_to(target.name)
    with pytest.raises(ValueError, match="already exists"):
        atomic_create_bytes(link, b"replacement")
    assert link.is_symlink()
    assert target.read_bytes() == b"original" if not dangling else not target.exists()


def test_atomic_create_preserves_a_destination_created_during_staging(
    tmp_path, monkeypatch
):
    target = tmp_path / "requested"
    real_link = os.link

    def competing_link(source, destination):
        target.write_bytes(b"another writer")
        real_link(source, destination)

    monkeypatch.setattr(os, "link", competing_link)
    with pytest.raises(ValueError, match="already exists"):
        atomic_create_bytes(target, b"our output")
    assert target.read_bytes() == b"another writer"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(os.name != "posix", reason="POSIX link semantics")
def test_atomic_write_rechecks_hard_links_before_publication(tmp_path):
    target = tmp_path / "requested"
    target.write_bytes(b"original")
    alias = tmp_path / "created-while-rendering"

    def writer(staging):
        staging.write_bytes(b"new")
        os.link(target, alias)

    with pytest.raises(OSError, match="hard link") as failure:
        atomic_write_via_temp(target, writer)
    assert failure.value.errno == errno.EMLINK
    assert failure.value.filename == str(target)
    assert target.read_bytes() == alias.read_bytes() == b"original"
    assert os.path.samefile(target, alias)
    assert set(tmp_path.iterdir()) == {target, alias}


def test_raster_encoder_failure_does_not_expose_staging_name(tmp_path, monkeypatch):
    target = tmp_path / "requested.png"
    target.write_bytes(b"original")
    monkeypatch.setattr(QImage, "save", lambda *a, **kw: False)
    with pytest.raises(ValueError, match="Failed to write PNG") as failure:
        _write("png", target)
    assert ".chemvas-" not in str(failure.value)
    assert ".tmp" not in str(failure.value)
    assert target.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink traversal")
@pytest.mark.parametrize("component", ["missing", "file"])
def test_write_rejects_unresolvable_parent_inside_symlink(tmp_path, component):
    (tmp_path / "file").write_bytes(b"not a directory")
    victim = tmp_path / "actual.txt"
    victim.write_bytes(b"original")
    alias = tmp_path / "alias.txt"
    alias.symlink_to(f"{component}/../actual.txt")
    assert not alias.exists()
    with pytest.raises(OSError):
        atomic_write_text(alias, "changed")
    assert alias.is_symlink()
    assert victim.read_bytes() == b"original"


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink traversal")
def test_write_follows_valid_relative_link_chain_to_new_leaf(tmp_path):
    sub = tmp_path / "physical" / "sub"
    sub.mkdir(parents=True)
    (tmp_path / "directory").symlink_to(sub, target_is_directory=True)
    link = tmp_path / "first.txt"
    link.symlink_to("second.txt")
    second = tmp_path / "second.txt"
    second.symlink_to("directory/../new.txt")
    atomic_write_text(link, "created")
    assert link.is_symlink() and second.is_symlink()
    assert (sub.parent / "new.txt").read_text() == "created"
    assert not (tmp_path / "new.txt").exists()


# Path() drops a trailing separator and a "." component, so each of these would
# silently become the file "out" (or name a directory). The raw text decides.
_DIRECTORY_STYLE_SUFFIXES = ["/", "/.", "/./", "/..", "//"]


def _raw_output(tmp_path, kind, suffix):
    extension = ".cdxml" if kind == "save" else "." + kind
    return str(tmp_path / ("out" + extension)) + suffix


@pytest.mark.parametrize("kind", ["text", "create", "save", "mol", "svg", "png", "pdf"])
@pytest.mark.parametrize("suffix", _DIRECTORY_STYLE_SUFFIXES)
def test_directory_style_output_text_is_rejected_before_any_write(
    tmp_path, monkeypatch, kind, suffix
):
    monkeypatch.setattr(
        "chemvas.ui.export.figure_export_service.render_export_plan",
        lambda *a, **kw: pytest.fail("directory-style path reached the renderer"),
    )
    raw = _raw_output(tmp_path, kind, suffix)
    with pytest.raises(ValueError, match="not a directory"):
        _write(kind, raw)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("raw", ["", ".", "..", "./", "../"])
@pytest.mark.parametrize("kind", ["text", "create"])
def test_bare_directory_names_are_not_output_files(tmp_path, monkeypatch, kind, raw):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="not a directory"):
        _write(kind, raw)
    assert list(tmp_path.iterdir()) == []


def test_atomic_writers_reject_a_trailing_dot_component_in_a_path_string(tmp_path):
    existing = tmp_path / "out"
    existing.write_bytes(b"original")
    for raw in (str(existing) + "/.", str(existing) + "/"):
        with pytest.raises(ValueError, match="not a directory"):
            atomic_write_text(raw, "changed")
        with pytest.raises(ValueError, match="not a directory"):
            atomic_write_via_temp(raw, lambda tmp: tmp.write_bytes(b"changed"))
    assert existing.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [existing]


@pytest.mark.parametrize("name", ["out.cdxml", "out", "dir.name", "a b.svg", "x..y"])
def test_ordinary_file_names_remain_valid(tmp_path, name):
    path = tmp_path / name
    atomic_write_text(str(path), "text")
    assert path.read_text() == "text"
    created = tmp_path / ("created-" + name)
    atomic_create_bytes(str(created), b"bytes")
    assert created.read_bytes() == b"bytes"


# Raw user paths and symlink targets. The Windows policy runs on that text,
# before Path or Win32 can drop a trailing dot or space. "." and ".." stay
# directory components. POSIX keeps the characters, including in link targets.
_TRAILING_DOT_OR_SPACE_TEXTS = (
    "file.txt.",
    "file.txt ",
    "file.txt. ",
    "file.txt .",
    "file..",
    "...",
    ". ",
    ".. ",
    "dir./file.txt",
    "dir /file.txt",
    "dir/bar../file.txt",
    "dir/../file.txt.",
    "dir/.../file.txt",
    r"dir.\file.txt",
    r"dir\file.txt.",
    r"C:\dir.\file.txt",
    r"C:..\file.txt.",
    "new.txt.",
    "new.txt ",
    "sub./new.txt",
    "sub/../new.txt.",
    r"..\new.txt.",
    r".\sub.\new.txt",
)

_PRESERVED_DOT_TRAVERSAL_TEXTS = (
    "file.txt",
    "dir.name",
    "a b.svg",
    "x..y",
    ".hidden",
    "dir/file.txt",
    "dir/./file.txt",
    "./file.txt",
    "dir/../file.txt",
    "../file.txt",
    r"dir\file.txt",
    r".\file.txt",
    r"..\file.txt",
    r"C:.\file.txt",
    r"C:..\file.txt",
    "C:/./file.txt",
    "C:/../file.txt",
    "new.txt",
    "sub/./new.txt",
    "sub/../new.txt",
    r"sub\..\new.txt",
)


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("text", _PRESERVED_DOT_TRAVERSAL_TEXTS)
def test_output_policy_keeps_dot_directories_and_parent_traversal(text, windows):
    assert document_io._validate_output_path_text(text, windows=windows) == text


@pytest.mark.parametrize("text", _TRAILING_DOT_OR_SPACE_TEXTS)
def test_windows_policy_rejects_trailing_dot_or_space_before_normalization(text):
    with pytest.raises(ValueError, match="trailing dot or space"):
        document_io._validate_output_path_text(text, windows=True)


@pytest.mark.parametrize("text", _TRAILING_DOT_OR_SPACE_TEXTS)
def test_posix_policy_keeps_trailing_dot_or_space(text):
    assert document_io._validate_output_path_text(text, windows=False) == text


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize(
    "text", ["", ".", "..", "./", "../", "dir/", "dir/.", "dir/..", "dir/./"]
)
def test_directory_leaves_stay_rejected_under_both_output_policies(text, windows):
    with pytest.raises(ValueError, match="not a directory"):
        document_io._validate_output_path_text(text, windows=windows)


@pytest.mark.parametrize("text", ["C:", "C:.", "C:..", "dir\\", "dir\\.", "dir\\.."])
def test_windows_directory_names_are_rejected_on_every_platform(text):
    with pytest.raises(ValueError, match="not a directory"):
        document_io._validate_output_path_text(text, windows=True)


def test_public_validator_keeps_parent_traversal_on_every_platform():
    raw = "dir/../file.txt"
    assert document_io.validate_output_path_text(raw) == raw


def test_public_validator_applies_the_host_trailing_dot_policy():
    raw = "dir./file.txt."
    if os.name == "nt":
        with pytest.raises(ValueError, match="trailing dot or space"):
            document_io.validate_output_path_text(raw)
    else:
        assert document_io.validate_output_path_text(raw) == raw


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink semantics")
@pytest.mark.parametrize("target_text", ["new/", "new/.", "new/./", "new/.."])
@pytest.mark.parametrize("chained", [False, True])
def test_dangling_symlink_target_text_is_judged_before_path_normalizes_it(
    tmp_path, target_text, chained
):
    link = tmp_path / "requested.txt"
    if chained:
        (tmp_path / "hop.txt").symlink_to(target_text)
        link.symlink_to("hop.txt")
    else:
        link.symlink_to(target_text)
    with pytest.raises(ValueError, match="not a directory"):
        atomic_write_text(link, "changed")
    assert link.is_symlink()
    assert not (tmp_path / "new").exists()
    assert {p.name for p in tmp_path.iterdir()} == (
        {"requested.txt", "hop.txt"} if chained else {"requested.txt"}
    )


@pytest.mark.parametrize("kind", ["text", "save", "mol", "svg", "png", "pdf"])
def test_directory_destination_is_refused_without_staging(tmp_path, kind):
    path = tmp_path / ("folder." + ("cdxml" if kind == "save" else kind))
    path.mkdir()
    with pytest.raises(OSError) as failure:
        _write(kind, path)
    assert failure.value.errno == errno.EISDIR
    assert failure.value.filename == str(path)
    assert list(tmp_path.iterdir()) == [path]
    assert list(path.iterdir()) == []


def _forbid_opening(monkeypatch, forbidden):
    """Fail the test if the special file is opened through any open API."""

    def refusing(real_open):
        def checked(file, *args, **kwargs):
            if (
                not isinstance(file, int)
                and os.path.lexists(file)
                and os.path.samefile(file, forbidden)
            ):
                pytest.fail(f"opened non-regular destination {forbidden}")
            return real_open(file, *args, **kwargs)

        return checked

    monkeypatch.setattr(os, "open", refusing(os.open))
    monkeypatch.setattr(io, "open", refusing(io.open))


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFOs")
@pytest.mark.parametrize("via_symlink", [False, True])
@pytest.mark.parametrize("kind", ["text", "save", "mol", "svg", "png", "pdf"])
def test_fifo_destination_is_never_opened_or_replaced(
    tmp_path, monkeypatch, kind, via_symlink
):
    fifo = tmp_path / ("pipe.mol" if kind == "mol" else "pipe")
    os.mkfifo(fifo)
    path = fifo
    if via_symlink:
        path = tmp_path / ("link." + ("cdxml" if kind == "save" else kind))
        path.symlink_to(fifo.name)
    _forbid_opening(monkeypatch, fifo)
    with pytest.raises(OSError) as failure:
        _write(kind, path)
    assert failure.value.errno == errno.EINVAL
    assert failure.value.filename == str(path)
    assert stat.S_ISFIFO(fifo.lstat().st_mode)
    assert path.is_symlink() == via_symlink
    assert {p.name for p in tmp_path.iterdir()} == {fifo.name, path.name}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFOs")
def test_fifo_baseline_check_does_not_block_or_replace(tmp_path, monkeypatch):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    staged = []

    def writer(staging):
        staged.append(staging)
        staging.write_bytes(b"new")

    _forbid_opening(monkeypatch, fifo)
    with pytest.raises(OSError):
        atomic_write_via_temp(fifo, writer, baseline=document_io.DiskBaseline(None))
    assert staged == []
    assert stat.S_ISFIFO(fifo.lstat().st_mode)
    assert list(tmp_path.iterdir()) == [fifo]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFOs")
def test_destination_swapped_for_fifo_during_write_is_not_replaced(tmp_path):
    target = tmp_path / "requested"
    target.write_bytes(b"original")

    def writer(staging):
        staging.write_bytes(b"new")
        target.unlink()
        os.mkfifo(target)

    with pytest.raises(OSError) as failure:
        atomic_write_via_temp(target, writer)
    assert failure.value.errno == errno.EINVAL
    assert stat.S_ISFIFO(target.lstat().st_mode)
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFOs")
def test_hash_of_a_fifo_swapped_in_after_the_last_check_does_not_block(tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(OSError) as failure:
        document_io._disk_sha256(fifo)
    assert failure.value.errno == errno.EINVAL


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFOs")
def test_atomic_create_leaves_an_existing_fifo_untouched(tmp_path, monkeypatch):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    _forbid_opening(monkeypatch, fifo)
    with pytest.raises(ValueError, match="already exists"):
        atomic_create_bytes(fifo, b"content")
    assert stat.S_ISFIFO(fifo.lstat().st_mode)
    assert list(tmp_path.iterdir()) == [fifo]

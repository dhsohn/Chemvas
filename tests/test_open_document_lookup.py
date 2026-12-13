from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from chemvas.ui.session import open_document_lookup
from chemvas.ui.session.open_document_lookup import (
    find_open_document,
    normalized_path_key,
)


def _window(canvases):
    return SimpleNamespace(
        tab_references=SimpleNamespace(all_canvases=lambda: canvases)
    )


def _paths(mapping):
    return lambda canvas: mapping.get(id(canvas))


def test_finds_the_window_and_canvas_showing_the_path():
    a, b = object(), object()
    window = _window([a, b])
    result = find_open_document(
        "/lab/y.cdxml",
        windows=[window],
        path_of=_paths({id(a): "/lab/x.cdxml", id(b): "/lab/y.cdxml"}),
    )
    assert result == (window, b)


def test_returns_none_when_no_window_has_the_path():
    a = object()
    window = _window([a])
    result = find_open_document(
        "/lab/z.cdxml", windows=[window], path_of=_paths({id(a): "/lab/x.cdxml"})
    )
    assert result is None


def test_matches_regardless_of_path_spelling():
    a = object()
    window = _window([a])
    result = find_open_document(
        "/lab/sub/../x.cdxml",
        windows=[window],
        path_of=_paths({id(a): "/lab/x.cdxml"}),
    )
    assert result == (window, a)


def test_ignores_unsaved_canvases_with_no_path():
    a = object()
    window = _window([a])
    result = find_open_document(
        "/lab/x.cdxml", windows=[window], path_of=_paths({})
    )  # path_of → None
    assert result is None


def test_scans_multiple_windows_and_returns_first_match():
    a, b = object(), object()
    first = _window([a])
    second = _window([b])
    result = find_open_document(
        "/lab/x.cdxml",
        windows=[first, second],
        path_of=_paths({id(a): "/other.cdxml", id(b): "/lab/x.cdxml"}),
    )
    assert result == (second, b)


def test_matches_an_existing_symlink_alias(tmp_path):
    source = tmp_path / "source.cdxml"
    alias = tmp_path / "alias.cdxml"
    source.write_text("document", encoding="utf-8")
    alias.symlink_to(source)
    canvas = object()
    window = _window([canvas])

    result = find_open_document(
        str(alias),
        windows=[window],
        path_of=_paths({id(canvas): str(source)}),
    )

    assert result == (window, canvas)


def test_matches_an_existing_hard_link_alias(tmp_path):
    source = tmp_path / "source.cdxml"
    alias = tmp_path / "alias.cdxml"
    source.write_text("document", encoding="utf-8")
    os.link(source, alias)
    canvas = object()
    window = _window([canvas])

    result = find_open_document(
        str(alias),
        windows=[window],
        path_of=_paths({id(canvas): str(source)}),
    )

    assert result == (window, canvas)


def test_can_exclude_the_canvas_being_saved(tmp_path):
    path = tmp_path / "source.cdxml"
    path.write_text("document", encoding="utf-8")
    canvas = object()
    window = _window([canvas])

    result = find_open_document(
        str(path),
        windows=[window],
        path_of=_paths({id(canvas): str(path)}),
        exclude_canvas=canvas,
    )

    assert result is None


def test_normalized_key_is_absolute_and_platform_normalized(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    key = normalized_path_key("a.cdxml")
    assert os.path.isabs(key)
    assert key == os.path.normcase(key)


def test_missing_path_case_folds_on_a_case_insensitive_macos_volume(monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(os.path, "normcase", lambda path: path)
    monkeypatch.setattr(
        "chemvas.ui.session.open_document_lookup._path_is_on_case_insensitive_volume",
        lambda _path: True,
    )

    assert normalized_path_key("/Lab/Foo.cdxml") == normalized_path_key(
        "/Lab/foo.cdxml"
    )


def test_missing_path_preserves_case_on_a_case_sensitive_macos_volume(monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(os.path, "normcase", lambda path: path)
    monkeypatch.setattr(
        "chemvas.ui.session.open_document_lookup._path_is_on_case_insensitive_volume",
        lambda _path: False,
    )

    assert normalized_path_key("/Lab/Foo.cdxml") != normalized_path_key(
        "/Lab/foo.cdxml"
    )


def test_case_probe_never_uses_the_parent_side_of_a_mount(monkeypatch):
    mount = Path("/Volumes/CaseSensitive")

    def exists(path):
        return path == mount

    def stat(path):
        device = 2 if path == mount else 1
        return SimpleNamespace(st_dev=device)

    monkeypatch.setattr("pathlib.Path.exists", exists)
    monkeypatch.setattr("pathlib.Path.stat", stat)
    samefile = mock.Mock(side_effect=AssertionError("crossed the mount boundary"))
    monkeypatch.setattr(os.path, "samefile", samefile)

    assert (
        open_document_lookup._path_is_on_case_insensitive_volume(
            str(mount / "new.cdxml")
        )
        is False
    )
    samefile.assert_not_called()


def test_case_probe_fails_closed_after_an_unconfirmed_same_device_probe(monkeypatch):
    project = Path("/Volumes/CaseSensitive/project")
    devices = {
        project: 2,
        project.parent: 2,
        project.parent.parent: 1,
    }

    monkeypatch.setattr("pathlib.Path.exists", lambda path: path == project)
    monkeypatch.setattr(
        "pathlib.Path.stat",
        lambda path: SimpleNamespace(st_dev=devices[path]),
    )
    samefile = mock.Mock(side_effect=FileNotFoundError)
    monkeypatch.setattr(os.path, "samefile", samefile)

    assert (
        open_document_lookup._path_is_on_case_insensitive_volume(
            str(project / "new.cdxml")
        )
        is False
    )
    samefile.assert_called_once_with(project, project.with_name("Project"))


@pytest.mark.skipif(sys.platform != "linux", reason="Linux path keys preserve case")
def test_key_is_case_sensitive_on_linux():
    assert normalized_path_key("/Lab/Foo.cdxml") != normalized_path_key(
        "/Lab/foo.cdxml"
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path keys ignore case")
def test_key_is_case_insensitive_on_windows():
    assert normalized_path_key("C:/Lab/Foo.cdxml") == normalized_path_key(
        "C:/Lab/foo.cdxml"
    )


def test_nonexistent_path_resolves_a_symlinked_parent(tmp_path):
    physical = tmp_path / "physical"
    physical.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(physical, target_is_directory=True)

    assert normalized_path_key(str(alias / "new.cdxml")) == normalized_path_key(
        str(physical / "new.cdxml")
    )


@pytest.mark.parametrize("fmt", ["mol", "svg", "cdxml"])
@pytest.mark.parametrize("existing", [True, False])
def test_output_checks_relative_link_destination(tmp_path, fmt, existing):
    target = tmp_path / ("notes.MOL" if fmt == "cdxml" else "notes.CDXML")
    if existing:
        target.write_bytes(b"original")
    folder = tmp_path / "links"
    folder.mkdir()
    link = folder / f"out.{fmt}"
    try:
        link.symlink_to(Path("..") / target.name)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="extension|Cannot write"):
        open_document_lookup.checked_output_destination(str(link), fmt)
    assert link.is_symlink()
    assert target.read_bytes() == b"original" if existing else not target.exists()


@pytest.mark.parametrize("attribute", ["file_path", "protected_import_source_path"])
@pytest.mark.parametrize("other_window", [True, False])
def test_exports_protect_document_aliases(
    tmp_path, monkeypatch, attribute, other_window
):
    target = tmp_path / "working.cdxml"
    target.write_bytes(b"original")
    alias = tmp_path / "figure.v2"
    try:
        os.link(target, alias)
    except OSError:
        pytest.skip("hard links unavailable")
    metadata = SimpleNamespace(file_path=None, protected_import_source_path=None)
    setattr(metadata, attribute, str(target))
    state = SimpleNamespace(document_metadata_state=metadata)
    window = _window([SimpleNamespace(runtime_state=state)])
    monkeypatch.setattr(
        open_document_lookup, "open_windows", lambda: [window] if other_window else []
    )
    with pytest.raises(ValueError, match="open Chemvas document"):
        open_document_lookup.checked_output_destination(
            str(alias), "svg", None if other_window else metadata
        )
    assert target.read_bytes() == b"original"


def test_figure_custom_suffix_and_tiff_alias_are_allowed(tmp_path):
    for name, fmt in (("scheme.v2", "svg"), ("plot.TIF", "tiff")):
        path = tmp_path / name
        assert open_document_lookup.checked_output_destination(str(path), fmt) == str(
            path.resolve()
        )

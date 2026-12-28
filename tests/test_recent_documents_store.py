from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from chemvas.ui.window import recent_documents_store
from chemvas.ui.window.recent_documents_logic import MAX_RECENT
from chemvas.ui.window.recent_documents_store import (
    clear_recent,
    load_recent,
    record_recent,
    save_recent,
)
from tests.document_file_helpers import read_payload, write_payload_text


def test_load_prunes_legacy_document_paths(tmp_path):
    recent = tmp_path / "recent.json"
    canonical = tmp_path / "drawing.cdxml"
    legacy = tmp_path / "legacy-document.json"
    canonical.write_text("{}")
    legacy.write_text("{}")
    write_payload_text(
        recent,
        json.dumps(
            {
                "version": 1,
                "paths": [str(legacy), str(canonical)],
            }
        ),
    )

    assert load_recent(path=recent) == [str(canonical)]


def test_record_ignores_legacy_document_paths(tmp_path):
    recent = tmp_path / "recent.json"
    legacy = tmp_path / "legacy-document.json"
    legacy.write_text("{}")

    assert record_recent(str(legacy), path=recent) == []
    assert not recent.exists()


def test_record_stores_absolute_paths(tmp_path, monkeypatch):
    recent = tmp_path / "recent.json"
    monkeypatch.chdir(tmp_path)
    (tmp_path / "rel.cdxml").write_text("{}")

    record_recent("rel.cdxml", path=recent)

    stored = load_recent(path=recent)
    assert stored == [str(tmp_path / "rel.cdxml")]


def test_load_prunes_entries_whose_files_vanished(tmp_path):
    recent = tmp_path / "recent.json"
    present = tmp_path / "here.cdxml"
    present.write_text("{}")
    save_recent([str(present), str(tmp_path / "gone.cdxml")], path=recent)

    assert load_recent(path=recent) == [str(present)]


def test_load_is_forgiving_of_a_missing_or_broken_file(tmp_path):
    missing = tmp_path / "nope.json"
    assert load_recent(path=missing) == []

    broken = tmp_path / "broken.json"
    broken.write_text("{ not json")
    assert load_recent(path=broken) == []


def test_clear_empties_the_list(tmp_path):
    recent = tmp_path / "recent.json"
    present = tmp_path / "a.cdxml"
    present.write_text("{}")
    record_recent(str(present), path=recent)

    clear_recent(path=recent)

    assert load_recent(path=recent) == []
    assert read_payload(recent.read_text(encoding="utf-8"))["paths"] == []


def test_most_recent_first_ordering(tmp_path):
    recent = tmp_path / "recent.json"
    for name in ("a", "b", "c"):
        target = tmp_path / f"{name}.cdxml"
        target.write_text("{}")
        record_recent(str(target), path=recent)

    loaded = load_recent(path=recent)
    assert [Path(p).name for p in loaded] == [
        "c.cdxml",
        "b.cdxml",
        "a.cdxml",
    ]


def test_record_dedupes_symlinks_preserving_the_latest_spelling(tmp_path):
    recent = tmp_path / "recent.json"
    target = tmp_path / "target.cdxml"
    target.write_text("{}")
    link = tmp_path / "link.cdxml"
    link.symlink_to(target)
    record_recent(str(link), path=recent)
    assert record_recent(str(target), path=recent) == [str(target)]
    assert record_recent(str(link), path=recent) == [str(link)]


def test_load_dedupes_existing_symlink_entries_without_rewriting(tmp_path):
    recent = tmp_path / "recent.json"
    target = tmp_path / "target.cdxml"
    target.write_text("{}")
    link = tmp_path / "link.cdxml"
    link.symlink_to(target)
    save_recent([str(link), str(target)], path=recent)
    before = recent.read_bytes()
    assert load_recent(path=recent) == [str(link)]
    assert recent.read_bytes() == before


def test_invalid_recent_path_does_not_block_other_entries(tmp_path):
    recent = tmp_path / "recent.json"
    target = tmp_path / "target.cdxml"
    target.write_text("{}")
    save_recent(["invalid\0.cdxml", str(target)], path=recent)
    assert load_recent(path=recent) == [str(target)]


def _hard_link(alias, target):
    try:
        alias.hardlink_to(target)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"hard links unavailable: {error}")


def test_opening_an_alias_does_not_evict_the_oldest_distinct_drawing(tmp_path):
    recent = tmp_path / "recent.json"
    drawings = [tmp_path / f"work-{i}.cdxml" for i in range(MAX_RECENT)]
    for drawing in drawings:
        drawing.write_bytes(b"same contents")
    save_recent([str(path) for path in drawings], path=recent)
    alias = tmp_path / "alias.cdxml"
    _hard_link(alias, drawings[0])

    expected = [str(alias), *(str(path) for path in drawings[1:])]
    assert record_recent(str(alias), path=recent) == expected
    assert load_recent(path=recent) == expected


def test_load_dedupes_hard_links_until_the_names_refer_to_different_files(tmp_path):
    recent = tmp_path / "recent.json"
    first = tmp_path / "a.cdxml"
    first.write_text("one")
    second = tmp_path / "b.cdxml"
    _hard_link(second, first)
    save_recent([str(second), str(first)], path=recent)
    before = recent.read_bytes()

    assert load_recent(path=recent) == [str(second)]
    assert recent.read_bytes() == before
    staged = tmp_path / "replacement.cdxml"
    staged.write_text("two")
    staged.replace(second)
    assert load_recent(path=recent) == [str(second), str(first)]
    assert record_recent(str(first), path=recent) == [str(first), str(second)]


def test_load_skips_a_directory_that_replaced_a_document(tmp_path):
    recent = tmp_path / "recent.json"
    folder = tmp_path / "moved.cdxml"
    drawing = tmp_path / "actual.cdxml"
    drawing.touch()
    folder.mkdir()
    save_recent([str(folder), str(drawing)], path=recent)
    assert load_recent(path=recent) == [str(drawing)]


@pytest.mark.parametrize("stat_fails", [True, False])
def test_unavailable_file_numbers_keep_distinct_paths(
    tmp_path, monkeypatch, stat_fails
):
    recent = tmp_path / "recent.json"
    first = tmp_path / "a.cdxml"
    second = tmp_path / "b.cdxml"
    first.touch()
    second.touch()

    def file_stat(path):
        if stat_fails:
            raise OSError("file identity unavailable")
        return SimpleNamespace(st_dev=7, st_ino=0, st_nlink=2)

    monkeypatch.setattr(
        recent_documents_store, "os", SimpleNamespace(path=os.path, stat=file_stat)
    )
    record_recent(str(first), path=recent)
    assert record_recent(str(second), path=recent) == [str(second), str(first)]

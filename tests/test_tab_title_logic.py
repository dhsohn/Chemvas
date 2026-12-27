from __future__ import annotations

from chemvas.ui.window.tab_title_logic import (
    APP_TITLE_SUFFIX,
    UNSAVED_MARKER,
    decorate_tab_title,
    window_title,
)


def test_clean_tab_title_is_the_plain_name():
    assert decorate_tab_title("Aspirin.cdxml", dirty=False) == "Aspirin.cdxml"


def test_dirty_tab_title_gets_the_unsaved_marker():
    result = decorate_tab_title("Aspirin.cdxml", dirty=True)
    assert result == f"{UNSAVED_MARKER} Aspirin.cdxml"
    assert result.startswith(UNSAVED_MARKER)


def test_window_title_uses_native_modified_placeholder_not_the_dot():
    # The title bar relies on Qt's [*] + setWindowModified for the native hint,
    # so the ● dot (used on tabs) never appears here.
    title = window_title("Canvas 1")
    assert title == f"Canvas 1 — {APP_TITLE_SUFFIX}[*]"
    assert UNSAVED_MARKER not in title
    assert title.endswith("[*]")


def test_window_title_escapes_literal_qt_placeholders_in_file_names():
    # In a doubled pair Qt displays one literal [*] even in a modified window.
    assert window_title("aryl-[*]-site.mol") == "aryl-[*][*]-site.mol — Chemvas[*]"
    assert window_title("isomer[*][*].cdxml") == "isomer[*][*][*][*].cdxml — Chemvas[*]"
    assert decorate_tab_title("aryl-[*]-site.mol", dirty=False) == "aryl-[*]-site.mol"

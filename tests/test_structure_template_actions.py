from __future__ import annotations

import math
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox

from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.domain.document import (
    CLIPBOARD_SELECTION_VERSION,
    validate_clipboard_selection_payload,
)
from chemvas.domain.structure_templates import (
    STRUCTURE_TEMPLATES,
    StructureTemplate,
    structure_template,
)
from chemvas.features.document_composition import compose_document_state
from chemvas.ui.canvas.canvas_document_state import snapshot_canvas_document_state
from chemvas.ui.scene import structure_template_actions
from chemvas.ui.scene.scene_clipboard_transaction_logic import clipboard_paste_offset
from chemvas.ui.scene.structure_template_actions import (
    TEMPLATE_ALIASES,
    StructureTemplateDialog,
    insert_structure_template,
    insert_structure_template_for_window,
    structure_template_payload,
    template_matches,
    viewport_center_for,
)
from chemvas.ui.selection.selection_queries import selected_ids_for


@pytest.fixture(scope="module", autouse=True)
def application():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def _empty():
    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [],
            "bonds": [],
        }
    )


def _box_center(canvas, atom_ids):
    atoms = [canvas.model.atoms[atom_id] for atom_id in atom_ids]
    xs = [atom.x for atom in atoms]
    ys = [atom.y for atom in atoms]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def _point(canvas, atom_id):
    atom = canvas.model.atoms[atom_id]
    return atom.x, atom.y


def _document(canvas):
    """Document snapshot without the id counter, which undo need not rewind."""
    state = snapshot_canvas_document_state(canvas)
    state["model"].pop("next_atom_id", None)
    return state


def _new_atom_ids(canvas, before_next_atom_id):
    return {atom_id for atom_id in canvas.model.atoms if atom_id >= before_next_atom_id}


def _assert_inserted_graph(canvas, template: StructureTemplate, atom_ids, center):
    """The canvas holds the template's graph, scaled to the style's bond length."""
    bond_length = canvas.renderer.style.bond_length_px
    left, top, right, bottom = template.bounds()
    mapping = {}
    for index, atom in enumerate(template.atoms):
        x = center[0] + (atom.x - (left + right) / 2) * bond_length
        y = center[1] + (atom.y - (top + bottom) / 2) * bond_length
        (atom_id,) = [
            candidate
            for candidate in atom_ids
            if math.dist((x, y), _point(canvas, candidate)) < 1e-6
        ]
        assert canvas.model.atoms[atom_id].element == atom.element
        mapping[index] = atom_id
    assert len(set(mapping.values())) == len(template.atoms)
    expected = {
        (frozenset((mapping[bond.a], mapping[bond.b])), bond.order)
        for bond in template.bonds
    }
    actual = {
        (frozenset((bond.a, bond.b)), bond.order)
        for bond in canvas.model.bonds
        if bond is not None and bond.a in atom_ids
    }
    assert actual == expected
    for bond in canvas.model.bonds:
        if bond is None or bond.a not in atom_ids:
            continue
        assert bond.style == ("double" if bond.order == 2 else "single")
        a, b = canvas.model.atoms[bond.a], canvas.model.atoms[bond.b]
        assert math.dist((a.x, a.y), (b.x, b.y)) == pytest.approx(bond_length)


@pytest.mark.parametrize("template", STRUCTURE_TEMPLATES, ids=lambda t: t.key)
def test_every_template_payload_passes_clipboard_validation(template):
    payload = structure_template_payload(
        template,
        center=(10.0, -20.0),
        bond_length=30.0,
        version=CLIPBOARD_SELECTION_VERSION,
    )
    assert validate_clipboard_selection_payload(payload)
    assert len(payload["atoms"]) == len(template.atoms)
    assert len(payload["bonds"]) == len(template.bonds)
    assert all(atom["explicit_label"] is False for atom in payload["atoms"])


INSERTED_KEYS = ["pyridine", "thiophene", "pyrrole", "pph3", "bipyridine", "tbscl"]


@pytest.mark.parametrize("key", INSERTED_KEYS)
def test_insert_places_selected_graph_centered_with_single_undo(key):
    template = structure_template(key)
    center = (320.0, 240.0)
    with offscreen_canvas(_empty(), command="template-insert") as (canvas, _):
        before = _document(canvas)
        before_next_atom_id = canvas.model.next_atom_id
        assert insert_structure_template(canvas, template, center=center)
        atom_ids = _new_atom_ids(canvas, before_next_atom_id)
        assert len(atom_ids) == len(template.atoms)
        assert _box_center(canvas, atom_ids) == pytest.approx(center)
        _assert_inserted_graph(canvas, template, atom_ids, center)

        selected_atoms, selected_bonds = selected_ids_for(canvas)
        covered = set(selected_atoms)
        for bond_id in selected_bonds:
            bond = canvas.model.bonds[bond_id]
            covered.update((bond.a, bond.b))
        assert covered == atom_ids

        history = canvas.services.history_service
        history.undo()
        assert _document(canvas) == before
        history.redo()
        assert _new_atom_ids(canvas, before_next_atom_id) == atom_ids
        _assert_inserted_graph(canvas, template, atom_ids, center)


def test_repeated_insert_cascades_and_default_uses_view_center():
    template = structure_template("furan")
    with offscreen_canvas(_empty(), command="template-repeat") as (canvas, _):
        center = viewport_center_for(canvas)
        bond_length = canvas.renderer.style.bond_length_px
        first_next = canvas.model.next_atom_id
        assert insert_structure_template(canvas, template)
        first = _new_atom_ids(canvas, first_next)
        assert _box_center(canvas, first) == pytest.approx(center)

        second_next = canvas.model.next_atom_id
        assert insert_structure_template(canvas, template)
        second = _new_atom_ids(canvas, second_next)
        assert len(second) == len(template.atoms)
        dx, dy = clipboard_paste_offset(1, bond_length)
        assert _box_center(canvas, second) == pytest.approx(
            (center[0] + dx, center[1] + dy)
        )
        history = canvas.services.history_service
        history.undo()
        assert set(canvas.model.atoms) == first
        history.undo()
        assert not canvas.model.atoms


def test_dialog_lists_categories_and_only_accepts_a_template():
    dialog = StructureTemplateDialog()
    ok_button = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert dialog.selected_template() is None
    assert not ok_button.isEnabled()
    category = dialog.tree.topLevelItem(0)
    dialog.tree.setCurrentItem(category)
    assert dialog.selected_template() is None
    assert not dialog.select_template("missing")
    assert dialog.select_template("pyridine")
    assert dialog.selected_template() == structure_template("pyridine")
    assert ok_button.isEnabled()
    listed = {
        dialog.tree.topLevelItem(index).child(child).text(0)
        for index in range(dialog.tree.topLevelItemCount())
        for child in range(dialog.tree.topLevelItem(index).childCount())
    }
    assert listed == {template.name for template in STRUCTURE_TEMPLATES}
    ok_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    dialog.close()


def _rows(dialog):
    """Template rows by key, across all categories."""
    return {
        item.data(0, Qt.ItemDataRole.UserRole): item
        for index in range(dialog.tree.topLevelItemCount())
        for item in (
            dialog.tree.topLevelItem(index).child(child)
            for child in range(dialog.tree.topLevelItem(index).childCount())
        )
    }


def _visible_keys(dialog):
    return {key for key, item in _rows(dialog).items() if not item.isHidden()}


def _category(dialog, name):
    for index in range(dialog.tree.topLevelItemCount()):
        item = dialog.tree.topLevelItem(index)
        if item.text(0).startswith(name):
            return item
    raise AssertionError(name)


def _keys_matching(query):
    return {t.key for t in STRUCTURE_TEMPLATES if template_matches(t, query)}


def test_aliases_name_real_templates():
    keys = {template.key for template in STRUCTURE_TEMPLATES}
    assert set(TEMPLATE_ALIASES) <= keys
    assert all(aliases for aliases in TEMPLATE_ALIASES.values())


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("pyridine", {"pyridine", "bipyridine"}),
        ("PYRIDINE", {"pyridine", "bipyridine"}),
        ("c5h5n", {"pyridine"}),
        ("C4H4N2", {"pyrimidine", "pyrazine"}),
        ("thf", {"tetrahydrofuran"}),
        ("oxolane", {"tetrahydrofuran"}),
        ("PPh\u2083", {"pph3"}),
        ("2,2'-bipyridyl", {"bipyridine"}),
        ("TBDMS", {"tbscl"}),
        ("boc anhydride", {"boc2o"}),
        ("tosyl", {"tscl"}),
        ("azine", {"pyridine", "pyrimidine", "pyrazine", "piperazine"}),
        ("zzz", set()),
    ],
)
def test_template_search_matches_name_formula_and_alias(query, expected):
    assert _keys_matching(query) == expected


def test_blank_search_matches_everything():
    assert _keys_matching("") == {t.key for t in STRUCTURE_TEMPLATES}
    assert _keys_matching("  \t ") == {t.key for t in STRUCTURE_TEMPLATES}
    assert _keys_matching("-") == {t.key for t in STRUCTURE_TEMPLATES}


def test_dialog_search_hides_and_disables_filtered_rows():
    dialog = StructureTemplateDialog()
    ok_button = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert dialog.select_template("pyridine")
    dialog.search.setText("thf")
    assert _visible_keys(dialog) == {"tetrahydrofuran"}
    # The filtered-out selection is dropped; the first hit takes its place.
    assert dialog.selected_template() == structure_template("tetrahydrofuran")
    assert ok_button.isEnabled()
    pyridine = _rows(dialog)["pyridine"]
    assert pyridine.isHidden()
    assert not pyridine.flags() & Qt.ItemFlag.ItemIsSelectable
    assert not pyridine.flags() & Qt.ItemFlag.ItemIsEnabled
    assert not dialog.select_template("pyridine")
    assert dialog.selected_template() == structure_template("tetrahydrofuran")
    assert _category(dialog, "Ligands").isHidden()
    assert not _category(dialog, "Saturated heterocycles").isHidden()
    assert "1 of" in dialog.status.text()

    dialog.search.clear()
    assert len(_visible_keys(dialog)) == len(STRUCTURE_TEMPLATES)
    assert pyridine.flags() & Qt.ItemFlag.ItemIsSelectable
    assert dialog.selected_template() == structure_template("tetrahydrofuran")
    assert dialog.select_template("pyridine")
    dialog.close()


def test_dialog_without_matches_has_no_selection():
    dialog = StructureTemplateDialog()
    ok_button = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert dialog.select_template("furan")
    dialog.search.setText("zzz")
    assert _visible_keys(dialog) == set()
    assert dialog.selected_template() is None
    assert not ok_button.isEnabled()
    assert dialog.preview.template() is None
    assert "No structures match" in dialog.status.text()
    ok_button.click()
    assert dialog.result() != QDialog.DialogCode.Accepted
    dialog.close()


def test_dialog_categories_are_distinct_collapsible_headings():
    dialog = StructureTemplateDialog()
    headings = [
        dialog.tree.topLevelItem(index)
        for index in range(dialog.tree.topLevelItemCount())
    ]
    assert all(not item.icon(0).isNull() for item in _rows(dialog).values())
    for heading in headings:
        assert heading.font(0).bold()
        assert heading.isFirstColumnSpanned()
        assert heading.text(0).endswith(f"({heading.childCount()})")
        assert heading.isExpanded()

    ligands = _category(dialog, "Ligands")
    assert dialog.select_template("tmeda")
    ligands.setExpanded(False)
    # Folding a heading hides its rows, so a row inside cannot stay chosen.
    assert dialog.selected_template() is None
    dialog.search.setText("bpy")
    assert ligands.isExpanded()
    assert dialog.selected_template() == structure_template("bipyridine")
    dialog.search.clear()
    assert not ligands.isExpanded()
    assert dialog.selected_template() is None
    assert dialog.select_template("tmeda")
    assert ligands.isExpanded()
    dialog.close()


def test_dialog_preview_follows_selection():
    dialog = StructureTemplateDialog()
    assert dialog.preview.template() is None
    assert not dialog.preview_name.text().strip()
    assert not dialog.preview_detail.text().strip()
    assert dialog.select_template("pyridine")
    assert dialog.preview.template() == structure_template("pyridine")
    assert dialog.preview_name.text() == "Pyridine"
    assert "C\u2085H\u2085N" in dialog.preview_detail.text()
    dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0))
    dialog.tree.clearSelection()
    assert dialog.preview.template() is None
    dialog.close()


def test_the_list_and_the_preview_end_at_the_same_height():
    dialog = StructureTemplateDialog()
    dialog.show()
    QApplication.processEvents()
    assert dialog.tree.geometry().bottom() == dialog.preview.geometry().bottom()
    assert dialog.select_template("pyridine")
    QApplication.processEvents()
    assert dialog.tree.geometry().bottom() == dialog.preview.geometry().bottom()
    dialog.close()


def test_double_click_accepts_a_row_but_not_a_heading():
    dialog = StructureTemplateDialog()
    assert dialog.select_template("pyridine")
    dialog.tree.itemDoubleClicked.emit(dialog.tree.topLevelItem(0), 0)
    assert dialog.result() != QDialog.DialogCode.Accepted
    dialog.tree.itemDoubleClicked.emit(_rows(dialog)["pyridine"], 0)
    assert dialog.result() == QDialog.DialogCode.Accepted
    dialog.close()


def test_search_box_keys_move_through_results_and_accept():
    dialog = StructureTemplateDialog()
    dialog.show()
    dialog.search.setText("azine")
    assert dialog.selected_template() == structure_template("pyridine")
    QTest.keyClick(dialog.search, Qt.Key.Key_Down)
    assert dialog.selected_template() == structure_template("pyrimidine")
    QTest.keyClick(dialog.search, Qt.Key.Key_Up)
    assert dialog.selected_template() == structure_template("pyridine")
    assert dialog.search.text() == "azine"
    QTest.keyClick(dialog.search, Qt.Key.Key_Down)
    QTest.keyClick(dialog.search, Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.selected_template() == structure_template("pyrimidine")
    dialog.close()


def test_search_arrows_skip_headings_and_insert_the_next_category_result():
    dialog = StructureTemplateDialog()
    dialog.show()
    QTest.keyClicks(dialog.search, "pyridine")
    for key, expected in [
        (Qt.Key.Key_Down, "bipyridine"),
        (Qt.Key.Key_Up, "pyridine"),
        (Qt.Key.Key_Up, "pyridine"),
        (Qt.Key.Key_Down, "bipyridine"),
    ]:
        QTest.keyClick(dialog.search, key)
        assert dialog.selected_template() == structure_template(expected)
        assert dialog.preview.template() == dialog.selected_template()
    assert dialog.search.text() == "pyridine"
    QTest.keyClick(dialog.search, Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.selected_template() == structure_template("bipyridine")
    dialog.close()


def test_search_navigation_skips_folded_categories_and_stops_at_the_first_row():
    dialog = StructureTemplateDialog()
    dialog.show()
    first = _category(dialog, "Aromatic heterocycles")
    first.setExpanded(False)
    QTest.keyClick(dialog.search, Qt.Key.Key_Down)
    expected = _category(dialog, "Saturated heterocycles").child(0)
    assert dialog.tree.currentItem() is expected
    QTest.keyClick(dialog.search, Qt.Key.Key_PageUp)
    assert dialog.tree.currentItem() is expected
    assert dialog.selected_template() is not None
    assert not first.isExpanded()
    QTest.keyClick(dialog.search, Qt.Key.Key_Escape)
    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected


def _window_for(canvas):
    return SimpleNamespace(
        tab_references=SimpleNamespace(active_canvas_or_none=lambda _index: canvas),
        runtime_state=SimpleNamespace(last_canvas_tab_index=0),
    )


def _scripted_dialog(key, result):
    class ScriptedDialog:
        def __init__(self, _parent) -> None:
            pass

        def deleteLater(self):
            pass

        def exec(self):
            return result

        def selected_template(self):
            return structure_template(key)

    return ScriptedDialog


def test_window_action_inserts_choice_and_ignores_cancel(monkeypatch):
    with offscreen_canvas(_empty(), command="template-window") as (canvas, _):
        window = _window_for(canvas)
        before = _document(canvas)
        monkeypatch.setattr(
            structure_template_actions,
            "StructureTemplateDialog",
            _scripted_dialog("piperidine", QDialog.DialogCode.Rejected),
        )
        insert_structure_template_for_window(window)
        assert _document(canvas) == before

        monkeypatch.setattr(
            structure_template_actions,
            "StructureTemplateDialog",
            _scripted_dialog("piperidine", QDialog.DialogCode.Accepted),
        )
        insert_structure_template_for_window(window)
        elements = sorted(atom.element for atom in canvas.model.atoms.values())
        # Piperidine's N–H is an explicit hydrogen atom.
        assert elements == ["C", "C", "C", "C", "C", "H", "N"]
        assert _box_center(canvas, set(canvas.model.atoms)) == pytest.approx(
            viewport_center_for(canvas)
        )
        canvas.services.history_service.undo()
        assert _document(canvas) == before


def test_window_action_reports_refused_template(monkeypatch):
    messages = []
    monkeypatch.setattr(
        structure_template_actions.QMessageBox,
        "warning",
        lambda _parent, _title, message: messages.append(message),
    )

    def refuse(*_args, **_kwargs):
        raise ValueError("refused")

    monkeypatch.setattr(structure_template_actions, "insert_structure_template", refuse)
    monkeypatch.setattr(
        structure_template_actions,
        "StructureTemplateDialog",
        _scripted_dialog("furan", QDialog.DialogCode.Accepted),
    )
    with offscreen_canvas(_empty(), command="template-refused") as (canvas, _):
        before = _document(canvas)
        insert_structure_template_for_window(_window_for(canvas))
        assert messages == ["refused"]
        assert _document(canvas) == before


def test_window_action_without_canvas_does_nothing(monkeypatch):
    opened = []
    monkeypatch.setattr(
        structure_template_actions,
        "StructureTemplateDialog",
        lambda parent: opened.append(parent),
    )
    insert_structure_template_for_window(_window_for(None))
    assert opened == []


def test_exact_abbreviation_wins_over_earlier_partial_match():
    dialog = StructureTemplateDialog()
    dialog.select_template("cbzcl")
    dialog.search.setText("BzCl")
    assert _visible_keys(dialog) == {"bzcl", "cbzcl"}
    assert dialog.selected_template() == structure_template("bzcl")
    assert dialog.preview.template() == structure_template("bzcl")
    dialog.close()

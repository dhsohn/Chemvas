"""Insert a named structure template through the canvas paste path.

A template becomes an ordinary Chemvas selection payload, so insertion shares
paste's native-document guard, one-step history and selection of the result.
"""

from __future__ import annotations

import re
import unicodedata
from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtGui import QIcon, QKeyEvent
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.domain.structure_templates import (
    TEMPLATE_CATEGORIES,
    StructureTemplate,
    structure_template,
    templates_in_category,
)
from chemvas.ui.canvas.canvas_format_access import clipboard_selection_version_for
from chemvas.ui.canvas.input_view_access import reveal_selection_for
from chemvas.ui.dialogs.dialog_layout import (
    DIALOG_SPACING,
    dialog_column,
    secondary_label,
)
from chemvas.ui.scene.scene_clipboard_logic import CLIPBOARD_SELECTION_FORMAT
from chemvas.ui.scene.scene_clipboard_transaction_logic import (
    clipboard_paste_offset,
    selection_payload_json,
)
from chemvas.ui.scene.structure_template_preview import (
    StructureTemplatePreview,
    render_structure_template_pixmap,
)
from chemvas.ui.window.main_window_ports import active_canvas_or_none_for_window

if TYPE_CHECKING:
    from PyQt6.QtCore import QObject

    from chemvas.ui.window.main_window_like import MainWindowLike

STRUCTURE_TEMPLATE_TITLE = "Insert Structure Template"
_BOND_STYLES = {1: "single", 2: "double"}
_TEMPLATE_KEY_ROLE = Qt.ItemDataRole.UserRole
_CATEGORY_ROLE = Qt.ItemDataRole.UserRole + 1
_ROW_FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
_RESULT_NAVIGATION_KEYS = frozenset(
    key.value
    for key in (
        Qt.Key.Key_Up,
        Qt.Key.Key_Down,
        Qt.Key.Key_PageUp,
        Qt.Key.Key_PageDown,
    )
)

_HEADING_HEIGHT = 28

_NON_ALNUM = re.compile(r"[^0-9a-z]+")
_SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

# Other names a chemist may type, by template key. The name and formula already
# match; these add synonyms, systematic names and the usual abbreviations.
TEMPLATE_ALIASES: dict[str, tuple[str, ...]] = {
    "pyridine": ("azine", "azabenzene"),
    "pyrimidine": ("1,3-diazine", "m-diazine"),
    "pyrazine": ("1,4-diazine", "p-diazine"),
    "pyrrole": ("1H-pyrrole",),
    "furan": ("oxole",),
    "thiophene": ("thiole",),
    "imidazole": ("1H-imidazole", "1,3-diazole", "glyoxaline"),
    "oxazole": ("1,3-oxazole",),
    "thiazole": ("1,3-thiazole",),
    "piperidine": ("azinane",),
    "piperazine": ("1,4-diazinane", "hexahydropyrazine"),
    "morpholine": ("1,4-oxazinane",),
    "tetrahydropyran": ("THP", "oxane"),
    "1,4-dioxane": ("dioxane", "p-dioxane"),
    "pyrrolidine": ("azolidine", "tetrahydropyrrole"),
    "tetrahydrofuran": ("THF", "oxolane"),
    "pph3": ("triphenylphosphane",),
    "pcy3": ("tricyclohexylphosphane",),
    "bipyridine": ("bpy", "bipy", "2,2'-bipyridyl", "2,2'-dipyridyl"),
    "tmeda": ("TEMED", "tetramethylethylenediamine"),
    "boc2o": ("Boc anhydride", "(Boc)2O", "di-tert-butyl pyrocarbonate"),
    "cbzcl": (
        "Cbz-Cl",
        "Z-Cl",
        "carbobenzoxy chloride",
        "benzyloxycarbonyl chloride",
    ),
    "ac2o": ("ethanoic anhydride",),
    "bzcl": ("Bz-Cl", "benzenecarbonyl chloride"),
    "bnbr": ("Bn-Br", "(bromomethyl)benzene", "alpha-bromotoluene"),
    "pmbcl": ("PMB-Cl", "PMB chloride", "MPM-Cl", "p-methoxybenzyl chloride"),
    "momcl": ("MOM-Cl", "MOM chloride", "chloro(methoxy)methane"),
    "dhp": ("dihydropyran", "3,4-dihydropyran"),
    "tmscl": ("TMS-Cl", "TMS chloride", "trimethylsilyl chloride"),
    "tbscl": ("TBS-Cl", "TBS chloride", "TBDMSCl", "TBDMS-Cl", "TBDMS chloride"),
    "tscl": (
        "Ts-Cl",
        "tosyl chloride",
        "tosyl",
        "4-methylbenzenesulfonyl chloride",
    ),
}


def structure_template_payload(
    template: StructureTemplate,
    *,
    center: tuple[float, float],
    bond_length: float,
    version: int,
) -> dict:
    """Selection payload with the template's bounding box centred on ``center``."""
    left, top, right, bottom = template.bounds()
    middle_x = (left + right) / 2.0
    middle_y = (top + bottom) / 2.0
    payload = {
        "format": CLIPBOARD_SELECTION_FORMAT,
        "version": version,
        "atoms": [
            {
                "id": atom_id,
                "element": atom.element,
                "x": center[0] + (atom.x - middle_x) * bond_length,
                "y": center[1] + (atom.y - middle_y) * bond_length,
                "color": "#000000",
                "explicit_label": False,
            }
            for atom_id, atom in enumerate(template.atoms)
        ],
        "bonds": [
            {
                "a": bond.a,
                "b": bond.b,
                "order": bond.order,
                "style": _BOND_STYLES[bond.order],
                "color": "#000000",
            }
            for bond in template.bonds
        ],
        "rings": [],
        "marks": [],
        "scene_items": [],
    }
    if not validate_clipboard_selection_payload(payload):
        raise ValueError(f"The {template.name} template is not a valid structure.")
    return payload


def viewport_center_for(canvas) -> tuple[float, float]:
    center = canvas.mapToScene(canvas.viewport().rect()).boundingRect().center()
    return center.x(), center.y()


def insert_structure_template(
    canvas,
    template: StructureTemplate,
    *,
    center: tuple[float, float] | None = None,
) -> bool:
    """Insert ``template`` centred on ``center`` (default: the visible view).

    The paste path shifts content by its cascade offset; the first insertion
    is pre-shifted by that offset so it lands centred, while repeating the same
    insertion still cascades instead of stacking on the previous copy.
    Only viewport-based insertion adjusts placement to fit the sheet.
    """
    bond_length = float(canvas.renderer.style.bond_length_px)
    target_x, target_y = viewport_center_for(canvas) if center is None else center
    offset_x, offset_y = clipboard_paste_offset(1, bond_length)
    payload = structure_template_payload(
        template,
        center=(target_x - offset_x, target_y - offset_y),
        bond_length=bond_length,
        version=clipboard_selection_version_for(canvas),
    )
    payload_json = selection_payload_json(payload)
    controller = canvas.services.scene_clipboard_controller
    inserted = controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, payload_json),
        template=True,
        on_sheet=center is None,
    )
    if inserted:
        # The pasted atoms are selected; the select tool lets the user drag them.
        canvas.services.tool_mode_controller.set_tool("select")
        if center is None:
            reveal_selection_for(canvas)
    return bool(inserted)


def _fold(text: str) -> str:
    """Case, accent, punctuation and subscript-insensitive form for matching."""
    return _NON_ALNUM.sub("", unicodedata.normalize("NFKD", text).casefold())


def _search_fields(template: StructureTemplate) -> tuple[str, ...]:
    return tuple(
        _fold(text)
        for text in (
            template.name,
            template.key,
            template.formula,
            *TEMPLATE_ALIASES.get(template.key, ()),
        )
    )


def template_matches(template: StructureTemplate, query: str) -> bool:
    """Whether every word of ``query`` is part of the name, key, formula or an alias."""
    tokens = [token for token in map(_fold, query.split()) if token]
    fields = _search_fields(template)
    return all(any(token in field for field in fields) for token in tokens)


def _subscripted(formula: str) -> str:
    return formula.translate(_SUBSCRIPT_DIGITS)


def _template_key(item: QTreeWidgetItem | None) -> str | None:
    if item is None:
        return None
    key = item.data(0, _TEMPLATE_KEY_ROLE)
    return key if isinstance(key, str) else None


class StructureTemplateDialog(QDialog):
    """Choose one template from the searchable, categorized library."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(STRUCTURE_TEMPLATE_TITLE)
        self._collapsed: set[str] = set()
        self._syncing = False

        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search by name, formula or alias")
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(128)
        self.search.setAccessibleName("Search structure templates")
        self.search.installEventFilter(self)

        self.tree = QTreeWidget(self)
        self.tree.setIconSize(QSize(54, 40))
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Structure", "Formula"])
        self.tree.setIndentation(14)
        self.tree.setAccessibleName("Structure templates")
        self.status = secondary_label(parent=self)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAccessibleName("Search results")
        self._populate_tree()
        self.tree.itemSelectionChanged.connect(self._sync_selection)
        self.tree.itemExpanded.connect(self._on_expansion_changed)
        self.tree.itemCollapsed.connect(self._on_expansion_changed)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.search.textChanged.connect(self._apply_filter)

        self.preview = StructureTemplatePreview(self)
        self.preview_name = QLabel(self)
        self.preview_name.setWordWrap(True)
        name_font = self.preview_name.font()
        name_font.setBold(True)
        self.preview_name.setFont(name_font)
        self.preview_detail = secondary_label(parent=self)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.buttons.accepted.connect(self._accept_selection)
        self.buttons.rejected.connect(self.reject)
        self._accept_button().setText("Insert")
        self._accept_button().setDefault(True)

        details = QVBoxLayout()
        details.setSpacing(4)
        details.addWidget(self.preview_name)
        details.addWidget(self.preview_detail)
        # One row under both panels, so that they end at the same height.
        body = QGridLayout()
        body.setHorizontalSpacing(DIALOG_SPACING)
        body.setVerticalSpacing(8)
        body.addWidget(self.search, 0, 0)
        body.addWidget(self.tree, 1, 0)
        body.addWidget(self.status, 2, 0, Qt.AlignmentFlag.AlignTop)
        body.addWidget(self.preview, 0, 1, 2, 1)
        body.addLayout(details, 2, 1)
        body.setRowStretch(1, 1)
        body.setColumnStretch(0, 3)
        body.setColumnStretch(1, 2)
        layout = dialog_column(self)
        layout.addLayout(body, 1)
        layout.addWidget(self.buttons)
        self.setTabOrder(self.search, self.tree)
        self.resize(840, 560)
        self.search.setFocus()
        self._apply_filter()
        self._sync_selection()

    def _populate_tree(self) -> None:
        ratio = self.devicePixelRatioF()
        header_font = self.tree.font()
        header_font.setBold(True)
        for category in TEMPLATE_CATEGORIES:
            category_item = QTreeWidgetItem(self.tree, [category])
            category_item.setData(0, _CATEGORY_ROLE, category)
            # Category rows group the list; only templates can be chosen.
            category_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            category_item.setFont(0, header_font)
            category_item.setSizeHint(0, QSize(0, _HEADING_HEIGHT))
            # The heading spans both columns, so it reads as a divider.
            category_item.setFirstColumnSpanned(True)
            for template in templates_in_category(category):
                item = QTreeWidgetItem(
                    category_item, [template.name, _subscripted(template.formula)]
                )
                item.setData(0, _TEMPLATE_KEY_ROLE, template.key)
                item.setFlags(_ROW_FLAGS)
                thumbnail = render_structure_template_pixmap(
                    template, self.tree.iconSize(), device_pixel_ratio=ratio
                )
                icon = QIcon(thumbnail)
                icon.addPixmap(thumbnail, QIcon.Mode.Selected)
                item.setIcon(0, icon)
                aliases = TEMPLATE_ALIASES.get(template.key)
                if aliases:
                    item.setToolTip(0, "Also known as " + ", ".join(aliases))
        self.tree.expandAll()
        header = self.tree.header()
        if header is not None:
            header.setStretchLastSection(False)
            header.setMinimumSectionSize(
                self.tree.fontMetrics().horizontalAdvance("Formula") + 38
            )
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)

    def _category_items(self) -> list[QTreeWidgetItem]:
        items = (
            self.tree.topLevelItem(index)
            for index in range(self.tree.topLevelItemCount())
        )
        return [item for item in items if item is not None]

    @staticmethod
    def _template_items(category_item: QTreeWidgetItem) -> list[QTreeWidgetItem]:
        items = (
            category_item.child(index) for index in range(category_item.childCount())
        )
        return [item for item in items if item is not None]

    def _is_reachable(self, item: QTreeWidgetItem) -> bool:
        """Chosen rows must be enabled, unfiltered and not folded away."""
        parent = item.parent()
        return (
            bool(item.flags() & Qt.ItemFlag.ItemIsSelectable)
            and not item.isHidden()
            and (parent is None or (parent.isExpanded() and not parent.isHidden()))
        )

    def _apply_filter(self, _text: str = "") -> None:
        query = self.search.text()
        filtering = any(_fold(word) for word in query.split())
        total = matched = 0
        first_match: QTreeWidgetItem | None = None
        exact: QTreeWidgetItem | None = None
        normalized = _fold(query)
        self._syncing = True
        try:
            for category_item in self._category_items():
                category = str(category_item.data(0, _CATEGORY_ROLE))
                rows = self._template_items(category_item)
                shown = 0
                for item in rows:
                    key = _template_key(item)
                    match = key is not None and template_matches(
                        structure_template(key), query
                    )
                    if not match:
                        item.setSelected(False)
                    item.setHidden(not match)
                    # A filtered-out row can no longer be chosen by any route.
                    item.setFlags(_ROW_FLAGS if match else Qt.ItemFlag.NoItemFlags)
                    if match:
                        if key and normalized == _fold(key):
                            exact = item
                        shown += 1
                        if first_match is None:
                            first_match = item
                total += len(rows)
                matched += shown
                category_item.setHidden(shown == 0)
                category_item.setText(
                    0, f"{category}  ({shown if filtering else len(rows)})"
                )
                # Searching opens every category that has a hit; clearing the
                # search restores the folds the user had chosen.
                category_item.setExpanded(filtering or category not in self._collapsed)
        finally:
            self._syncing = False
        self._drop_unreachable_selection()
        # BzCl also matches CbzCl. Prefer the exact key even during typing.
        if exact is not None:
            self.tree.setCurrentItem(exact)
        elif filtering and first_match is not None and not self.tree.selectedItems():
            self.tree.setCurrentItem(first_match)
        self._show_status(filtering, matched, total, query.strip())

    def _show_status(
        self, filtering: bool, matched: int, total: int, query: str
    ) -> None:
        if not filtering:
            self.status.setText(f"{total} structures")
        elif matched == 0:
            self.status.setText(f"No structures match \u201c{query}\u201d")
        else:
            self.status.setText(f"{matched} of {total} structures")

    def _on_expansion_changed(self, item: QTreeWidgetItem) -> None:
        if self._syncing:
            return
        if not self._filtering():
            category = str(item.data(0, _CATEGORY_ROLE))
            if item.isExpanded():
                self._collapsed.discard(category)
            else:
                self._collapsed.add(category)
        self._drop_unreachable_selection()

    def _filtering(self) -> bool:
        return any(_fold(word) for word in self.search.text().split())

    def _drop_unreachable_selection(self) -> None:
        if any(not self._is_reachable(item) for item in self.tree.selectedItems()):
            self.tree.clearSelection()

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        # Headings fold on double click; only a template row accepts the dialog.
        if _template_key(item) is not None:
            self._accept_selection()

    def _skip_result_heading(self, key: int) -> None:
        # Let Qt calculate page jumps and scrolling. A heading is useful when
        # folding categories in the tree, but cannot be inserted from search.
        current = self.tree.currentItem()
        if current is None or _template_key(current) is not None:
            return
        steps = (self.tree.itemBelow, self.tree.itemAbove)
        if key in (Qt.Key.Key_Up, Qt.Key.Key_PageUp):
            steps = steps[::-1]
        # At either end, fall back to the nearest result on the other side.
        for step in steps:
            item = step(current)
            while item is not None:
                if self._is_reachable(item):
                    self.tree.setCurrentItem(item)
                    return
                item = step(item)

    @override
    def eventFilter(self, a0: QObject | None, a1: QEvent | None) -> bool:
        # Arrow keys in the search box move through the results without leaving it.
        if (
            a0 is self.search
            and isinstance(a1, QKeyEvent)
            and a1.type() == QEvent.Type.KeyPress
            and a1.key() in _RESULT_NAVIGATION_KEYS
        ):
            QApplication.sendEvent(self.tree, a1)
            self._skip_result_heading(a1.key())
            return True
        return super().eventFilter(a0, a1)

    def _accept_button(self) -> QPushButton:
        button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if button is None:
            raise RuntimeError("Structure template dialog has no OK button.")
        return button

    def _sync_selection(self) -> None:
        template = self.selected_template()
        self._accept_button().setEnabled(template is not None)
        self.preview.set_template(template)
        if template is None:
            # The preview says what to do; a space keeps the height of each line.
            self.preview_name.setText(" ")
            self.preview_detail.setText(" ")
        else:
            self.preview_name.setText(template.name)
            self.preview_detail.setText(
                f"{_subscripted(template.formula)}  \u00b7  {template.category}"
            )

    def _accept_selection(self) -> None:
        if self.selected_template() is not None:
            self.accept()

    def selected_template(self) -> StructureTemplate | None:
        for item in self.tree.selectedItems():
            key = _template_key(item)
            if key is not None and self._is_reachable(item):
                return structure_template(key)
        return None

    def select_template(self, key: str) -> bool:
        """Select the row for ``key``; ``False`` if it is unlisted or filtered out."""
        for category_item in self._category_items():
            for item in self._template_items(category_item):
                if _template_key(item) != key:
                    continue
                if item.isHidden() or not item.flags() & Qt.ItemFlag.ItemIsSelectable:
                    return False
                category_item.setExpanded(True)
                self.tree.setCurrentItem(item)
                return True
        return False


def insert_structure_template_for_window(window: MainWindowLike) -> None:
    canvas = active_canvas_or_none_for_window(window)
    if canvas is None:
        return
    canvas.services.tool_controller.prepare_for_document_edit()
    dialog = StructureTemplateDialog(window)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        template = dialog.selected_template()
    finally:
        dialog.deleteLater()
    if template is None:
        return
    canvas.services.note_controller.finish_note_edit(after_modal=True)
    try:
        insert_structure_template(canvas, template)
    except ValueError as error:
        QMessageBox.warning(window, STRUCTURE_TEMPLATE_TITLE, str(error))


__all__ = [
    "STRUCTURE_TEMPLATE_TITLE",
    "TEMPLATE_ALIASES",
    "StructureTemplateDialog",
    "insert_structure_template",
    "insert_structure_template_for_window",
    "structure_template_payload",
    "template_matches",
    "viewport_center_for",
]

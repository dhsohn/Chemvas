"""User-facing, undoable sheet setup above the low-level document setter."""

from chemvas.ui.canvas.input_view_access import keep_sheet_fitted_for
from chemvas.ui.canvas.sheet_setup_access import (
    _run_sheet_setup_transaction,
    set_sheet_setup_for,
    sheet_setup_for,
)
from chemvas.ui.canvas.sheet_setup_logic import normalize_sheet_setup
from chemvas.ui.history.history_commands import SetSheetSetupCommand


def change_sheet_setup_for(
    canvas,
    size_name: str,
    orientation: str,
    custom_size_mm: tuple[float, float] | None = None,
) -> None:
    before = sheet_setup_for(canvas)
    after = normalize_sheet_setup(size_name, orientation, custom_size_mm)
    if before == after:
        return
    history = canvas.services.history_service
    history_snapshot = history.capture_stack_snapshot()

    def apply() -> None:
        set_sheet_setup_for(canvas, *after)
        history.push(SetSheetSetupCommand(before, after))

    try:
        _run_sheet_setup_transaction(canvas, apply)
    except Exception as error:
        history.restore_stack_snapshot(
            history_snapshot, error, phase="restoring failed sheet-size history"
        )
        raise
    keep_sheet_fitted_for(canvas)

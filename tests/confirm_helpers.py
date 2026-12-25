"""Let tests answer named-button confirmations through their ``question`` double."""

from __future__ import annotations

from unittest import mock

from PyQt6.QtWidgets import QMessageBox

from chemvas.ui.session import session_recovery_service
from chemvas.ui.window import main_window_cdxml_pages_actions as pages_actions
from chemvas.ui.window import main_window_document_action_service as document_actions


def _confirm_through_question(
    message_box, parent, title, text, action, *, default_action=False
) -> bool:
    answer = message_box.question(parent, title, text, action)
    return answer == QMessageBox.StandardButton.Yes


def patch_confirmations() -> list:
    """Unstarted patchers: ``Yes`` takes the named action, anything else cancels."""
    return [
        mock.patch.object(module, "confirm_action", _confirm_through_question)
        for module in (pages_actions, document_actions, session_recovery_service)
    ]

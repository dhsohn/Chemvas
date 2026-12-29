"""Runtime glue for autosave & session restore.

Owns the periodic snapshot timer, marks app-wide last-window shutdown before
deferred close snapshots run, records clean exit on ``QApplication.aboutToQuit``
unless that interrupts still-open windows, and supports explicit reconstruction
of previous session windows. All heavy lifting (what to persist, what to restore) lives in
:mod:`chemvas.features.session` / :mod:`chemvas.ui.session.session_snapshot_store`; this
class just wires those to Qt and the window services.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any, override

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QTimer
from PyQt6.QtWidgets import QMessageBox

from chemvas.features.session import (
    DocDescriptor,
    WithheldDoc,
    is_quit_pending,
    is_quitting,
    mark_quitting,
    set_quit_preparing,
    set_snapshot_hook,
)
from chemvas.shell.window_registry import (
    claim_document_name,
    release_document_name,
)
from chemvas.shell.window_registry import open_windows as default_open_windows
from chemvas.ui.canvas.canvas_document_metadata_state import document_dirty_status_for
from chemvas.ui.dialogs.action_prompt import confirm_action
from chemvas.ui.session.app_data_paths import existing_session_roots, sessions_dir
from chemvas.ui.session.session_snapshot_store import (
    SnapshotCleanupError,
    SnapshotRejectedError,
    new_session_store,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Sequence

    from chemvas.features.session import RestoredDoc
    from chemvas.ui.canvas.canvas_view import CanvasView
    from chemvas.ui.window.main_window_like import MainWindowLike

AUTOSAVE_INTERVAL_MS = 15_000


class _QuitEventFilter(QObject):
    def __init__(self, service, parent: QObject) -> None:
        super().__init__(parent)
        self._service = service

    @override
    def eventFilter(self, watched: QObject | None, event: QEvent | None) -> bool:
        if (
            watched is QCoreApplication.instance()
            and event is not None
            and event.type() == QEvent.Type.Quit
        ):
            return self._service.intercept_application_quit()
        return False


def collect_open_documents() -> list[DocDescriptor | WithheldDoc]:
    """Snapshot every open canvas, withholding unsaved adjusted or incomplete state.

    A saved document has no edits to recover, so it is recorded like any other
    saved document even when its snapshot would adjust data.
    """
    documents: list[DocDescriptor | WithheldDoc] = []
    for window in default_open_windows():
        for canvas in window.tab_references.all_canvases():
            metadata = canvas.runtime_state.document_metadata_state
            display_name = metadata.display_name
            try:
                state, warnings = (
                    canvas.services.canvas_document_session_service.snapshot_state_with_warnings()
                )
                dirty, state_digest = document_dirty_status_for(canvas, state)
            except (TypeError, ValueError, OverflowError, RecursionError) as exc:
                # We cannot tell whether the failed snapshot was clean. Keep
                # its last committed entry while saving the other drawings.
                documents.append(
                    WithheldDoc(
                        canvas, display_name, str(exc).strip() or type(exc).__name__
                    )
                )
                continue
            if dirty and warnings:
                documents.append(
                    WithheldDoc(
                        key=canvas, display_name=display_name, reason=" ".join(warnings)
                    )
                )
                continue
            documents.append(
                DocDescriptor(
                    state=state,
                    file_path=metadata.file_path,
                    display_name=display_name,
                    dirty=dirty,
                    state_digest=state_digest,
                    key=canvas,
                    protected_import_source_path=metadata.protected_import_source_path
                    if dirty
                    else None,
                )
            )
    return documents


def _withheld_notice(document: WithheldDoc, *, kept: bool) -> str:
    consequence = (
        "Recovery keeps its last autosaved copy; edits made since are not "
        "recoverable until this is resolved."
        if kept
        else "Recovery holds no copy of its unsaved edits until this is resolved."
    )
    return f"Autosave skipped {document.display_name}: {document.reason} {consequence}"


def _window_services(window: MainWindowLike) -> Any:
    return window.services


class SessionRecoveryService:
    def __init__(
        self,
        store,
        *,
        open_new_window: Callable[..., Any],
        open_windows=default_open_windows,
        services_for_window=_window_services,
        current_documents=collect_open_documents,
        interval_ms: int = AUTOSAVE_INTERVAL_MS,
        recovery_warnings: tuple[str, ...] = (),
        recovery_stores: tuple = (),
    ) -> None:
        self._store = store
        self._open_new_window = open_new_window
        self._open_windows = open_windows
        self._services_for_window = services_for_window
        self._current_documents = current_documents
        self._interval_ms = interval_ms
        self._timer: QTimer | None = None
        self._recovery_stores = (store, *recovery_stores)
        self._pending_release: list[tuple[Any, dict[str, tuple[str, ...]]]] = []
        self._recovering = False
        self._opened_recoveries: set[tuple[int, str]] = set()
        self._snapshot_error: str | None = None
        self._quit_warning: str | None = None
        self._recovery_warning = " ".join(recovery_warnings) or None
        self._cleanup_warning: str | None = None
        self._quit_filter: _QuitEventFilter | None = None
        self._closing_application = False

    def restore_previous(self, first_window) -> int:
        """Reopen the previous session's documents, reusing ``first_window``'s
        blank tab for the first one. Returns the count of recovered unsaved
        documents (a crash), which is also surfaced in the status bar.

        File → Recover Unsaved Work… calls this on a started service. The copies
        are snapshotted into this session at once, and a successful snapshot
        releases their originals.
        """
        if self._recovering or is_quit_pending():
            return 0
        if self._pending_release:
            # The copies were opened previously. Retry only the handoff.
            self.snapshot_now()
            return 0
        self._recovering = True
        pending: list[tuple[Any, dict[str, tuple[str, ...]]]] = []
        recovered = 0
        warnings: list[str] = []
        reference_window = first_window
        try:
            for store in self._recovery_stores:
                result = store.consume_previous_sessions()
                warnings.extend(result.warnings)
                for document in result.docs:
                    if not document.dirty:
                        continue
                    key = (
                        (id(store), document.recovery_key)
                        if document.recovery_key is not None
                        else None
                    )
                    if key is not None and key in self._opened_recoveries:
                        continue
                    blank = (
                        self._reusable_canvas(first_window) if recovered == 0 else None
                    )
                    reference_window = self._open_recovered_document(
                        document, reference_window, blank
                    )
                    if key is not None:
                        self._opened_recoveries.add(key)
                    recovered += 1
                pending.append((store, result.release))
        except Exception:
            self._recovery_warning = (
                "Recovery stopped. Original recovery files have been kept; "
                "any drawings already opened remain available."
            )
            self._publish_recovery_notice()
            raise
        finally:
            self._recovering = False
        # Publish source deletion eligibility only after every open succeeded.
        self._pending_release = [
            (store, release) for store, release in pending if release
        ]
        self._recovery_warning = " ".join(warnings) or None
        self._publish_recovery_notice()
        self.snapshot_now()
        if recovered:
            self._show_recovered_note(first_window, recovered)
        return recovered

    def _open_recovered_document(
        self,
        document: RestoredDoc,
        reference_window: MainWindowLike,
        blank: CanvasView | None,
    ) -> MainWindowLike:
        display_name = document.display_name
        if document.file_path:
            display_name = f"{display_name} (recovered copy)"
        # A copy that replaces the blank canvas may take over its
        # name. Any other name is claimed before a new window
        # allocates its own untitled name.
        claimed = (
            blank is None
            or blank.runtime_state.document_metadata_state.display_name != display_name
        )
        if claimed:
            display_name = claim_document_name(display_name)
        window: MainWindowLike | None = None
        try:
            window = (
                reference_window
                if blank is not None
                else self._open_new_window(reference_window)
            )
            services = self._services_for_window(window)
            canvas = services.canvas_document_service.open_state(
                window,
                state=document.state,
                file_path=None,
                display_name=display_name,
            )
            if document.protected_import_source_path:
                canvas.runtime_state.document_metadata_state.protected_import_source_path = document.protected_import_source_path
        except Exception:
            # A retry opens this copy under the same name, and a
            # window opened for it does not stay behind blank.
            if claimed:
                release_document_name(display_name)
            if window is not None and blank is None:
                window.close_after_confirmation()
            raise
        services.canvas_document_service.mark_dirty(canvas)
        services.canvas_document_service.refresh_tab_title(window, canvas)
        return window

    def recover_with_dialog(self, window: MainWindowLike) -> None:
        if self._recovering or is_quit_pending():
            return
        retrying_handoff = bool(self._pending_release)
        if not retrying_handoff:
            if not confirm_action(
                QMessageBox,
                window,
                "Recover Unsaved Work",
                "Open unsaved drawings from interrupted sessions as new copies? "
                "Your open drawings and saved files will stay unchanged.",
                "Recover",
                default_action=True,
            ):
                return
        # A pending handoff retries the snapshot and cleanup without reopening files.
        try:
            count = self.restore_previous(window)
        except Exception as error:
            QMessageBox.warning(
                window, "Recovery Stopped", f"{self._recovery_warning}\n{error}"
            )
            return
        if retrying_handoff:
            if self._pending_release:
                message = (
                    "Recovery cleanup is still pending. Chemvas will retry automatically. "
                    "To retry now, choose File > Recover Unsaved Work again."
                )
            else:
                message = (
                    "Recovery cleanup is complete. No drawings were reopened. "
                    "Choose File > Recover Unsaved Work again to check for "
                    "other unsaved drawings."
                )
            QMessageBox.information(window, "Recover Unsaved Work", message)
        elif self._recovery_warning:
            QMessageBox.warning(window, "Recovery Incomplete", self._recovery_warning)
        elif not count:
            QMessageBox.information(
                window, "Recover Unsaved Work", "No unsaved drawings were found."
            )

    def bind_window(self, window: MainWindowLike) -> None:
        status = self._services_for_window(window).status_service
        status.set_recovery_notice(window, self._recovery_notice())
        status.set_autosave_error(window, self._snapshot_error)
        status.set_quit_notice(window, self._quit_warning)

    def _recovery_notice(self) -> str | None:
        # The Recover dialog also shows the recovery warning; a later cleanup
        # failure has only this notice, so it is painted first.
        warnings = (self._cleanup_warning, self._recovery_warning)
        return " ".join(warning for warning in warnings if warning) or None

    def _publish_recovery_notice(self) -> None:
        for window in self._open_windows():
            self._services_for_window(window).status_service.set_recovery_notice(
                window, self._recovery_notice()
            )

    def _reusable_canvas(self, window: MainWindowLike) -> CanvasView | None:
        # A blank, untitled first window can host the first restored doc; once a
        # startup file (or an earlier restored doc) occupies it, later docs get
        # their own windows so single-document-per-window still holds.
        services = self._services_for_window(window)
        return services.canvas_document_service.reusable_open_target(window)

    def start(self, app) -> None:
        """Begin this session, snapshot immediately, and arm the periodic timer,
        the save hook, and the clean-exit hook."""
        if isinstance(app, QObject):
            app.setProperty("chemvasSessionRecovery", self)
        self._store.begin()
        for window in self._open_windows():
            self.bind_window(window)
        self.snapshot_now()
        set_snapshot_hook(self.snapshot_now)
        about_to_quit = getattr(app, "aboutToQuit", None)
        connect = getattr(about_to_quit, "connect", None)
        if callable(connect):
            connect(self._on_about_to_quit)
        last_window_closed = getattr(app, "lastWindowClosed", None)
        connect = getattr(last_window_closed, "connect", None)
        if callable(connect):
            connect(self._on_last_window_closed)
        self._timer = QTimer()
        if isinstance(app, QObject):
            self._timer.setParent(app)
        self._timer.setInterval(self._interval_ms)
        self._timer.timeout.connect(self.snapshot_now)
        self._timer.start()
        if isinstance(app, QObject):
            self._quit_filter = _QuitEventFilter(self, app)
            app.installEventFilter(self._quit_filter)

    def intercept_application_quit(self) -> bool:
        """Resolve all close prompts before Qt can remove the first window.

        Modal prompts run nested event loops, so deferred close snapshots and
        post-save snapshots otherwise see a progressively smaller workspace.
        After confirmation, the complete final snapshot stays frozen while the
        existing per-window preview shutdown finishes asynchronously. A later
        Quit closes the windows again, so a window whose confirmed close failed
        can still finish; each window's close state decides what that close does.
        """
        if self._closing_application:
            for window in self._open_windows():
                window.close()
            return bool(self._open_windows())
        windows = list(self._open_windows())
        if not windows:
            return False
        if is_quit_pending():
            return True
        self._set_quit_notice(None)
        set_quit_preparing(True)
        try:
            for window in windows:
                actions = self._services_for_window(window).document_action_service
                if not actions.confirm_close_window(window):
                    return True
            if list(self._open_windows()) != windows:
                self._set_quit_notice(
                    "Quit paused: the open windows changed. Try Quit again."
                )
                return True
            # Every canvas is now saved or explicitly discarded. Clean-exit
            # recovery needs only saved paths; serializing live discarded data
            # could withhold stale plans and undo the user's close decision.
            confirmed_documents = [
                DocDescriptor(
                    state={},
                    file_path=canvas.runtime_state.document_metadata_state.file_path,
                    display_name=canvas.runtime_state.document_metadata_state.display_name,
                    dirty=False,
                )
                for window in windows
                for canvas in window.tab_references.all_canvases()
            ]
            if not self.snapshot_now(documents=confirmed_documents):
                # Keep the previous snapshots and every live document. The
                # persistent autosave error explains why Quit could not finish.
                return True
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            self._set_quit_notice(f"Quit paused: {detail}")
            return True
        finally:
            set_quit_preparing(False)
        self._closing_application = True
        mark_quitting()
        for window in windows:
            window.setEnabled(False)
        for window in windows:
            window.close_after_confirmation()
        return True

    def snapshot_now(
        self, *, documents: Sequence[DocDescriptor | WithheldDoc] | None = None
    ) -> bool:
        """Persist the current open set without interrupting editing.

        Failures return False, retain source recovery sessions, and remain visible
        in each window until a later snapshot succeeds. A document withheld for
        adjusting or omitting data keeps its last snapshot while the others are
        saved; the autosave notice names it until a later snapshot saves it. The
        Quit coordinator may supply path-only descriptors after all close
        decisions are confirmed; ordinary autosave always collects and validates
        the full live state.
        """
        if self._recovering:
            return False
        if is_quitting():
            return True
        try:
            batch = list(self._current_documents() if documents is None else documents)
            recoverable, cleanup_pending = self._save_snapshot_batch(batch)
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            self._set_snapshot_error(f"Autosave paused: {detail}")
            return False
        withheld = [doc for doc in batch if isinstance(doc, WithheldDoc)]
        notices = [
            _withheld_notice(doc, kept=doc.key in recoverable) for doc in withheld
        ]
        if cleanup_pending:
            notices.append("Cleanup of old snapshots will be retried automatically.")
        self._set_snapshot_error(" ".join(notices) or None)
        # A withheld document may be a recovered copy, whose original is then
        # its only complete snapshot.
        if self._pending_release and not withheld and not cleanup_pending:
            self._release_recovered_sources()
        return True

    def _save_snapshot_batch(
        self, batch: list[DocDescriptor | WithheldDoc]
    ) -> tuple[set[Hashable], bool]:
        """Replace rejected entries in place and return recoverable keys and cleanup status."""
        while True:
            try:
                return self._store.save_documents(batch), False
            except SnapshotRejectedError as exc:
                # The store rolled back this attempt. Each retry withholds
                # one more drawing, using the same policy as collection.
                doc = exc.document
                if doc.key is None:
                    raise
                index = next(i for i, item in enumerate(batch) if item is doc)
                batch[index] = WithheldDoc(doc.key, doc.display_name, str(exc))
            except SnapshotCleanupError as exc:
                return exc.recoverable, True

    def _release_recovered_sources(self) -> None:
        """Release the recovery originals whose copies this session now persists.

        A failure keeps those originals and their pending cleanup for the next
        snapshot. It is a recovery notice rather than an autosave error: the
        copies are already persisted, so neither autosave nor Quit waits on it.
        """
        remaining: list[tuple[Any, dict[str, tuple[str, ...]]]] = []
        failures: list[str] = []
        for store, release in self._pending_release:
            try:
                store.release_sessions(release)
            except (OSError, ValueError) as exc:
                remaining.append((store, release))
                failures.append(str(exc).strip() or type(exc).__name__)
        self._pending_release = remaining
        warning = f"Recovery cleanup paused: {' '.join(failures)}" if failures else None
        if warning != self._cleanup_warning:
            self._cleanup_warning = warning
            self._publish_recovery_notice()

    def _set_snapshot_error(self, message: str | None) -> None:
        self._snapshot_error = message
        for window in self._open_windows():
            try:
                self._services_for_window(window).status_service.set_autosave_error(
                    window, message
                )
            except RuntimeError as exc:
                # A window can disappear between the registry read and Qt update.
                # A failed next tick republishes the error; a success clears it.
                detail = str(exc)
                if "wrapped C/C++ object" in detail and "has been deleted" in detail:
                    continue
                raise

    def _set_quit_notice(self, message: str | None) -> None:
        self._quit_warning = message
        for window in self._open_windows():
            self._services_for_window(window).status_service.set_quit_notice(
                window, message
            )

    def _on_about_to_quit(self) -> None:
        # Explicit Quit has already resolved every prompt and frozen the final
        # workspace. Automatic last-window exit retains its last open set. Both
        # set the quitting flag first. Without it, windows still open (e.g. OS
        # sign-out) have unresolved edits whose snapshots must be kept.
        interrupted = not is_quitting() and bool(self._open_windows())
        # Set either way, so later window closes cannot rewrite the open set.
        mark_quitting()
        if interrupted:
            return
        # Unwritable or full app-data is the one failure this can hit: the
        # manifest read already returns None for anything it cannot parse,
        # and the write is the atomic text writer. Quitting must not abort,
        # and the consequence is conservative — without the flag the next
        # launch treats this session as a crash and offers the work back.
        # Anything else here is a bug and now propagates.
        with contextlib.suppress(OSError):
            self._store.mark_clean_exit()

    def _on_last_window_closed(self) -> None:
        """Mark an automatic last-window quit before deferred close snapshots.

        Qt emits ``lastWindowClosed`` before the zero-delay snapshot scheduled
        by the window close handler, while ``aboutToQuit`` can arrive after it.
        Without this earlier hook, closing the final window can overwrite the
        session manifest with an empty open set just before a clean exit.
        """
        app = QCoreApplication.instance()
        quit_on_last_window_closed = getattr(app, "quitOnLastWindowClosed", None)
        if callable(quit_on_last_window_closed) and quit_on_last_window_closed():
            mark_quitting()
        if self._closing_application:
            # Explicit Quit also finishes on platforms configured to keep the
            # application running after the final ordinary window close.
            QTimer.singleShot(0, QCoreApplication.quit)

    def _show_recovered_note(self, window: MainWindowLike, count: int) -> None:
        status_bar = getattr(window, "statusBar", None)
        if not callable(status_bar):
            return
        noun = "document" if count == 1 else "documents"
        status_bar().showMessage(
            f"Recovered {count} unsaved {noun} from your last session.", 8000
        )


def create_session_recovery_service(
    *, open_new_window: Callable[..., Any]
) -> SessionRecoveryService:
    """Build the production recovery service, rooted at the app-data sessions dir.

    A single entry point keeps bootstrap startup decoupled from the store/paths
    modules (it imports only this factory).
    """
    root = sessions_dir()
    store = new_session_store(root)
    recovery_stores = tuple(
        new_session_store(candidate)
        for candidate in dict.fromkeys(existing_session_roots())
        if candidate.resolve() != root.resolve()
    )
    # Startup cleanup is the only path that retires clean sessions, in every
    # root recovery reads.
    for candidate in (store, *recovery_stores):
        candidate.prune_completed_sessions()
    available = any(
        candidate.unrestored_snapshot_directories()
        for candidate in (store, *recovery_stores)
    )
    warnings = (
        (
            "Unsaved work is available. Choose File → Recover Unsaved Work… to open copies.",
        )
        if available
        else ()
    )
    return SessionRecoveryService(
        store,
        open_new_window=open_new_window,
        recovery_warnings=warnings,
        recovery_stores=recovery_stores,
    )


def bind_recovery_for_window(window: MainWindowLike) -> None:
    app = QCoreApplication.instance()
    service = app.property("chemvasSessionRecovery") if app is not None else None
    if isinstance(service, SessionRecoveryService):
        service.bind_window(window)


def recover_unsaved_work_for_window(window: MainWindowLike) -> None:
    app = QCoreApplication.instance()
    service = app.property("chemvasSessionRecovery") if app is not None else None
    if isinstance(service, SessionRecoveryService):
        service.recover_with_dialog(window)


__all__ = [
    "AUTOSAVE_INTERVAL_MS",
    "SessionRecoveryService",
    "bind_recovery_for_window",
    "collect_open_documents",
    "create_session_recovery_service",
    "recover_unsaved_work_for_window",
]

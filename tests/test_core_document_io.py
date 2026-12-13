import errno
import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from unittest import mock

from chemvas.core import document_io
from chemvas.core.document_io import (
    ChemvasDocument,
    DiskBaseline,
    DocumentChangedOnDiskError,
    PinnedOutputPath,
    atomic_create_bytes,
    atomic_write_text,
    atomic_write_via_temp,
    create_document,
    parse_document,
    read_exact_snapshot,
    read_snapshot,
    strict_write_destination,
    write_snapshot,
)
from chemvas.domain.document import (
    CANVAS_FILE_VERSION,
    CHEMVAS_FILE_TYPE,
    serialize_settings,
)


def _settings() -> dict:
    return serialize_settings(
        bond_length_px=18.0,
        arrow_line_width=1.5,
        arrow_head_scale=0.4,
        orbital_phase_enabled=True,
        text_font_size=13,
        text_font_weight=600,
        text_italic=False,
        sheet_size="A4",
        sheet_orientation="portrait",
    )


def _model_state(
    atoms: dict | None = None,
    bonds: list | None = None,
    next_atom_id: int = 0,
) -> dict:
    return {
        "atoms": atoms or {},
        "bonds": bonds or [],
        "next_atom_id": next_atom_id,
    }


def _canvas_state(model: dict | None = None) -> dict:
    return {
        "model": model or _model_state(),
        "ring_fills": [],
        "notes": [],
        "marks": [],
        "arrows": [],
        "ts_brackets": [],
        "shapes": [],
        "orbitals": [],
        "settings": _settings(),
        "last_smiles_input": None,
    }


class DocumentIOTest(unittest.TestCase):
    def test_read_exact_document_returns_the_bytes_it_parsed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "document.json"
            write_snapshot(path, _canvas_state(), CANVAS_FILE_VERSION)

            read = read_exact_snapshot(path)

            self.assertEqual(read.source_bytes, path.read_bytes())
            self.assertEqual(read.document.payload["version"], CANVAS_FILE_VERSION)

    def test_read_exact_document_bounds_the_read_itself(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "document.json"
            write_snapshot(path, _canvas_state(), CANVAS_FILE_VERSION)
            size = path.stat().st_size

            read = read_exact_snapshot(path, max_bytes=size)
            self.assertEqual(len(read.source_bytes), size)

            with self.assertRaisesRegex(
                ValueError, f"exceeds the {size - 1}-byte limit"
            ):
                read_exact_snapshot(path, max_bytes=size - 1)

    def test_read_document_rejects_duplicate_json_object_keys(self) -> None:
        payload = {
            "type": CHEMVAS_FILE_TYPE,
            "version": CANVAS_FILE_VERSION,
            "schema": 1,
            "min_reader": "0.18.0",
            "state": _canvas_state(),
        }
        serialized = json.dumps(payload, separators=(",", ":"))
        nested_field = '"last_smiles_input":null'
        self.assertIn(nested_field, serialized)
        duplicate_payloads = (
            '{"type":"wrong",' + serialized[1:],
            serialized.replace(
                nested_field,
                '"last_smiles_input":"CC","last_smiles_input":null',
                1,
            ),
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate.json"
            for raw_payload in duplicate_payloads:
                with self.subTest(raw_payload=raw_payload):
                    path.write_text(raw_payload, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
                        read_snapshot(path)

    def test_atomic_create_stages_beside_physical_parent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sub = root / "real" / "sub"
            sub.mkdir(parents=True)
            link = root / "link"
            try:
                link.symlink_to(sub, target_is_directory=True)
            except OSError as exc:
                self.skipTest(str(exc))
            if not (link / "..").samefile(sub.parent):
                self.skipTest("OS collapses parent components before resolving links")

            output = link / ".." / "new.cdxml"
            with mock.patch.object(
                document_io, "_publish_new_file", wraps=document_io._publish_new_file
            ) as publish:
                atomic_create_bytes(output, b"content")
            staged, destination = publish.call_args.args
            self.assertTrue(staged.parent.samefile(destination.parent))
            self.assertEqual((sub.parent / output.name).read_bytes(), b"content")
            self.assertFalse((root / output.name).exists())

    @unittest.skipUnless(os.name == "posix", "POSIX directory traversal")
    def test_atomic_write_does_not_collapse_invalid_dotdot_onto_an_existing_file(
        self,
    ) -> None:
        # realpath(strict=False) lexically removes a missing component and a
        # non-directory, so missing/../victim and file/../victim both become
        # the existing victim. The write must fail and leave that file alone.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            victim = root / "victim.cdxml"
            victim.write_text("original", encoding="utf-8")
            blocker = root / "file"
            blocker.write_text("not-a-directory", encoding="utf-8")
            traversals = {
                "missing": os.path.join(directory, "missing", "..", "victim.cdxml"),
                "file": os.path.join(directory, "file", "..", "victim.cdxml"),
            }
            for label, path in traversals.items():
                with self.subTest(label=label):
                    with self.assertRaises(OSError):
                        atomic_write_text(path, "replacement")
                    self.assertEqual(victim.read_text(encoding="utf-8"), "original")
            self.assertFalse((root / "missing").exists())
            self.assertEqual(blocker.read_text(encoding="utf-8"), "not-a-directory")
            self.assertEqual(list(root.glob(".chemvas-*")), [])

    def test_atomic_write_follows_dotdot_only_through_a_real_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sub = root / "sub"
            sub.mkdir()
            path = sub / ".." / "saved.cdxml"
            self.assertTrue(
                os.path.samefile(strict_write_destination(path).parent, root)
            )
            atomic_write_text(path, "ok")
            self.assertEqual((root / "saved.cdxml").read_text(encoding="utf-8"), "ok")
            self.assertFalse((sub / "saved.cdxml").exists())

    def test_atomic_write_follows_directory_symlink_dotdot_and_a_final_symlink(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            real = root / "real"
            sub = real / "sub"
            sub.mkdir(parents=True)
            link = root / "link"
            target = real / "target.cdxml"
            alias = real / "alias.cdxml"
            target.write_text("old", encoding="utf-8")
            try:
                link.symlink_to(sub, target_is_directory=True)
                alias.symlink_to(target.name)
            except OSError as exc:
                self.skipTest(str(exc))
            if not (link / "..").samefile(real):
                self.skipTest("OS collapses parent components before resolving links")

            saved = link / ".." / "saved.cdxml"
            decoy = root / "saved.cdxml"
            decoy.write_text("do-not-touch", encoding="utf-8")
            self.assertTrue(
                os.path.samefile(strict_write_destination(saved).parent, real)
            )
            atomic_write_text(saved, "saved")
            self.assertEqual(
                (real / "saved.cdxml").read_text(encoding="utf-8"), "saved"
            )
            self.assertEqual(decoy.read_text(encoding="utf-8"), "do-not-touch")

            atomic_write_text(link / ".." / "alias.cdxml", "new")
            self.assertTrue(alias.is_symlink())
            self.assertEqual(os.readlink(alias), target.name)
            self.assertEqual(target.read_text(encoding="utf-8"), "new")

    def test_atomic_write_does_not_replace_a_symlink_loop(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            left = root / "left.cdxml"
            right = root / "right.cdxml"
            try:
                left.symlink_to(right.name)
                right.symlink_to(left.name)
            except OSError as exc:
                self.skipTest(str(exc))
            with self.assertRaises(OSError):
                atomic_write_text(left, "replacement")
            self.assertTrue(left.is_symlink())
            self.assertTrue(right.is_symlink())
            self.assertEqual(os.readlink(left), right.name)
            self.assertEqual(os.readlink(right), left.name)
            self.assertEqual(list(root.glob(".chemvas-*")), [])

    def test_atomic_create_bytes_never_replaces_an_existing_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "new.bin"

            atomic_create_bytes(path, b"first")
            self.assertEqual(path.read_bytes(), b"first")
            with self.assertRaisesRegex(ValueError, "already exists"):
                atomic_create_bytes(path, b"second")

            self.assertEqual(path.read_bytes(), b"first")
            self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])

    def test_reading_rejects_a_number_decimal_refuses_to_parse(self) -> None:
        # strict_json_loads parses floats as Decimal, which answers an
        # exponent past MAX_EMAX with InvalidOperation rather than inf. The
        # loader turns that into a ValueError; this pins that the reader keeps
        # reporting it as an invalid file. Session recovery reads documents
        # before the window exists and treats ValueError as "skip this one",
        # so an arithmetic error escaping here would abort startup instead.
        payload = json.dumps(
            {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.18.0",
                "state": _canvas_state(),
            }
        )
        oversized = payload.replace(
            '"version"', '"x": 1e99999999999999999999, "version"', 1
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "oversized.json"
            path.write_text(oversized, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
                read_snapshot(path)

    def test_failed_publish_closes_no_descriptor_it_no_longer_owns(self) -> None:
        # The staging file object closes the descriptor on its way out, so a
        # second close in the failure path would land on a number the process
        # may already have handed to an unrelated file.
        real_close = os.close
        closed_while_invalid: list[int] = []

        def recording_close(fd: int) -> None:
            try:
                os.fstat(fd)
            except OSError:
                closed_while_invalid.append(fd)
                return
            real_close(fd)

        def failing_link(source, target) -> None:
            raise OSError("injected link failure")

        real_fdopen = os.fdopen
        handles: list = []

        def recording_fdopen(fd, *args, **kwargs):
            handle = real_fdopen(fd, *args, **kwargs)
            handles.append(handle)
            return handle

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "new.bin"
            with (
                mock.patch("os.close", recording_close),
                mock.patch("os.fdopen", recording_fdopen),
                mock.patch("os.link", failing_link),
                self.assertRaisesRegex(OSError, "injected link failure"),
            ):
                atomic_create_bytes(path, b"payload")

            self.assertEqual(closed_while_invalid, [])
            # The other half of the same question: the staging file object has
            # to have closed it, so a leak is a failure here too.
            self.assertEqual([handle.closed for handle in handles], [True])
            self.assertFalse(path.exists())
            self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])

    def test_failed_handover_closes_the_descriptor_it_still_owns(self) -> None:
        # The one case where the descriptor is still ours: os.fdopen never took
        # it. Nothing else can close it, so this path has to.
        real_close = os.close
        closed_while_valid: list[int] = []

        def recording_close(fd: int) -> None:
            try:
                os.fstat(fd)
            except OSError:
                real_close(fd)
                return
            closed_while_valid.append(fd)
            real_close(fd)

        def failing_fdopen(fd, *args, **kwargs):
            raise OSError("injected handover failure")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "new.bin"
            with (
                mock.patch("os.close", recording_close),
                mock.patch("os.fdopen", failing_fdopen),
                self.assertRaisesRegex(OSError, "injected handover failure"),
            ):
                atomic_create_bytes(path, b"payload")

            self.assertEqual(len(closed_while_valid), 1)
            self.assertFalse(path.exists())
            self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])

    @staticmethod
    def _no_hardlinks(source, target) -> None:
        raise OSError(errno.ENOTSUP, "Operation not supported")

    def test_publishes_via_real_exclusive_rename_when_link_unsupported(self) -> None:
        # Only os.link is faked; the host's real rename primitive publishes.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "new.bin"
            with mock.patch("os.link", self._no_hardlinks):
                atomic_create_bytes(path, b"payload")

            self.assertEqual(path.read_bytes(), b"payload")
            self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])

    def test_real_exclusive_rename_collision_keeps_existing_contents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "existing.bin"
            path.write_bytes(b"original")
            with (
                mock.patch("os.link", self._no_hardlinks),
                self.assertRaisesRegex(ValueError, "already exists"),
            ):
                atomic_create_bytes(path, b"replacement")

            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])

    def test_link_and_exclusive_rename_both_unsupported_explains_and_cleans_up(
        self,
    ) -> None:
        # Seen on a real ExFAT volume (macOS): link and renamex_np both ENOTSUP.
        def unsupported_rename(source, target) -> None:
            raise OSError(errno.ENOTSUP, "Operation not supported", os.fspath(source))

        for destination_exists in (False, True):
            with (
                self.subTest(destination_exists=destination_exists),
                tempfile.TemporaryDirectory() as tmp,
            ):
                path = Path(tmp) / "out.bin"
                if destination_exists:
                    path.write_bytes(b"original")
                with (
                    mock.patch("os.link", self._no_hardlinks),
                    mock.patch.object(
                        document_io, "exclusive_rename", unsupported_rename
                    ),
                    self.assertRaises(OSError) as caught,
                ):
                    atomic_create_bytes(path, b"replacement")

                error = caught.exception
                self.assertNotIsInstance(error, FileExistsError)
                self.assertEqual(error.errno, errno.ENOTSUP)
                self.assertEqual(error.filename, str(path))
                self.assertIn("without overwriting", str(error))
                self.assertIn("another volume", str(error))
                self.assertIn(repr(str(path)), str(error))
                self.assertNotIn(".chemvas-create-", str(error))
                self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])
                if destination_exists:
                    self.assertEqual(path.read_bytes(), b"original")
                else:
                    self.assertFalse(path.exists())

    def test_exclusive_rename_other_errors_are_not_masked(self) -> None:
        def denied_rename(source, target) -> None:
            raise PermissionError(errno.EACCES, "Permission denied")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.bin"
            with (
                mock.patch("os.link", self._no_hardlinks),
                mock.patch.object(document_io, "exclusive_rename", denied_rename),
                self.assertRaises(OSError) as caught,
            ):
                atomic_create_bytes(path, b"payload")

            self.assertEqual(caught.exception.errno, errno.EACCES)
            self.assertNotIn("without overwriting", str(caught.exception))
            self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])

    @unittest.skipIf(sys.platform == "win32", "ctypes primitives are POSIX-only")
    def test_missing_libc_symbol_fails_closed_with_enotsup(self) -> None:
        class NoSymbols:
            pass

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "new.bin"
            with (
                mock.patch("os.link", self._no_hardlinks),
                mock.patch("ctypes.CDLL", return_value=NoSymbols()),
                self.assertRaises(OSError) as caught,
            ):
                atomic_create_bytes(path, b"payload")

            self.assertEqual(caught.exception.errno, errno.ENOTSUP)
            self.assertFalse(path.exists())
            self.assertEqual(list(path.parent.glob(".chemvas-create-*")), [])

    def test_create_document_wraps_state_in_chemvas_payload(self) -> None:
        state = _canvas_state()
        state["last_smiles_input"] = "CCO"

        document = create_document(state, version=CANVAS_FILE_VERSION)

        self.assertIsInstance(document, ChemvasDocument)
        self.assertEqual(
            document.payload,
            {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.26.0",
                "state": {**state, "last_smiles_input": None},
            },
        )
        self.assertIsNot(document.state, state)
        self.assertEqual(state["last_smiles_input"], "CCO")

    def test_parse_document_accepts_single_canvas_wrapped_payload(self) -> None:
        state = _canvas_state()
        payload = {
            "type": CHEMVAS_FILE_TYPE,
            "version": CANVAS_FILE_VERSION,
            "schema": 1,
            "min_reader": "0.18.0",
            "state": state,
        }

        wrapped = parse_document(payload)

        self.assertIs(wrapped.payload, payload)
        self.assertIs(wrapped.state, state)

    def test_parse_document_normalizes_once_and_reuses_the_normalized_state(
        self,
    ) -> None:
        state = _canvas_state()
        state["notes"] = [{"text": "한글", "x": Decimal("1.25"), "y": 2}]
        state["arrows"] = [
            {"kind": "arrow", "start": (Decimal("1.25"), 0), "end": (2, 3)}
        ]
        payload = {
            "type": CHEMVAS_FILE_TYPE,
            "version": CANVAS_FILE_VERSION,
            "schema": 1,
            "min_reader": "0.18.0",
            "state": state,
        }
        before = deepcopy(payload)
        with mock.patch.object(
            document_io,
            "normalize_json_numbers",
            wraps=document_io.normalize_json_numbers,
        ) as normalize:
            document = parse_document(payload)
        normalize.assert_called_once_with(payload)
        self.assertIs(document.state, document.payload["state"])
        self.assertIsNot(document.state, state)
        self.assertEqual(document.state["notes"][0]["x"], 1.25)
        self.assertIs(type(document.state["notes"][0]["x"]), float)
        self.assertEqual(document.state["arrows"][0]["start"], (1.25, 0))
        self.assertEqual(payload, before)
        # Like create_document, both views describe the same normalized document.
        document.state["notes"][0]["x"] = 7.0
        self.assertEqual(document.payload["state"]["notes"][0]["x"], 7.0)
        self.assertEqual(payload, before)

    def test_read_exact_document_normalizes_once_without_changing_source_hash(
        self,
    ) -> None:
        state = _canvas_state()
        state["notes"] = [{"text": "한글", "x": 1.25, "y": 2.0}]
        raw = (
            json.dumps(
                {
                    "type": CHEMVAS_FILE_TYPE,
                    "version": CANVAS_FILE_VERSION,
                    "schema": 1,
                    "min_reader": "0.18.0",
                    "state": state,
                },
                ensure_ascii=False,
                indent=3,
            ).encode("utf-8")
            + b"\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.json"
            path.write_bytes(raw)
            with mock.patch.object(
                document_io,
                "normalize_json_numbers",
                wraps=document_io.normalize_json_numbers,
            ) as normalize:
                read = read_exact_snapshot(path)
            self.assertEqual(normalize.call_count, 1)
            self.assertEqual(read.source_bytes, raw)
            self.assertEqual(
                read.document.source_sha256, hashlib.sha256(raw).hexdigest()
            )
            self.assertEqual(read.document.state, state)
            self.assertEqual(path.read_bytes(), raw)

    def test_parse_document_rejects_invalid_input_before_normalizing(self) -> None:
        for defect in ("wrapper", "model", "number", "settings"):
            with self.subTest(defect=defect):
                state = _canvas_state()
                payload = {
                    "type": CHEMVAS_FILE_TYPE,
                    "version": CANVAS_FILE_VERSION,
                    "schema": 1,
                    "min_reader": "0.18.0",
                    "state": state,
                }
                if defect == "wrapper":
                    payload["extra"] = []
                elif defect == "model":
                    del state["model"]["next_atom_id"]
                elif defect == "number":
                    state["notes"] = [
                        {"text": "x", "x": Decimal("0.100000000000000000001"), "y": 2}
                    ]
                else:
                    state["settings"]["arrow_head_scale"] = 0.9
                before = deepcopy(payload)
                with mock.patch.object(
                    document_io,
                    "normalize_json_numbers",
                    side_effect=AssertionError("must validate first"),
                ) as normalize:
                    with self.assertRaises(ValueError):
                        parse_document(payload)
                normalize.assert_not_called()
                self.assertEqual(payload, before)

    def test_parse_document_rejects_extra_wrapper_key_before_normalizing(self) -> None:
        state = _canvas_state()
        extra = []
        for _ in range(2000):
            extra = [extra]
        payload = {
            "type": CHEMVAS_FILE_TYPE,
            "version": CANVAS_FILE_VERSION,
            "schema": 1,
            "min_reader": "0.18.0",
            "state": state,
            "extra": extra,
        }

        with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
            parse_document(payload)

    def test_create_and_write_document_normalize_decimal_numbers(self) -> None:
        state = _canvas_state(
            _model_state(
                {
                    "0": {
                        "element": "C",
                        "x": Decimal("1.25"),
                        "y": 0.0,
                        "color": "#000000",
                        "explicit_label": False,
                    }
                },
                [],
                1,
            )
        )

        document = create_document(state, version=CANVAS_FILE_VERSION)

        self.assertEqual(document.state["model"]["atoms"]["0"]["x"], 1.25)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "decimal.json"
            write_snapshot(path, state, version=CANVAS_FILE_VERSION)
            loaded = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(loaded["state"]["model"]["atoms"]["0"]["x"], 1.25)

    def test_create_and_write_document_normalize_decimal_numbers_inside_tuples(
        self,
    ) -> None:
        state = _canvas_state()
        state["arrows"] = [
            {
                "kind": "arrow",
                "start": (Decimal("1.25"), 0.0),
                "end": (2.0, Decimal("3.5")),
            }
        ]

        document = create_document(state, version=CANVAS_FILE_VERSION)

        self.assertEqual(document.state["arrows"][0]["start"], (1.25, 0.0))
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "tuple-decimal.json"
            write_snapshot(path, state, version=CANVAS_FILE_VERSION)
            loaded = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(loaded["state"]["arrows"][0]["start"], [1.25, 0.0])
        self.assertEqual(loaded["state"]["arrows"][0]["end"], [2.0, 3.5])

    def test_parse_document_rejects_invalid_state_like_document_state(self) -> None:
        cases = (
            None,
            {},
            {"type": CHEMVAS_FILE_TYPE, "version": CANVAS_FILE_VERSION, "state": {}},
            {
                "type": "unexpected",
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.18.0",
                "state": _canvas_state(),
            },
            {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION + 1,
                "state": _canvas_state(),
            },
            {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.18.0",
                "state": {"active_sheet_index": 0, "sheets": []},
            },
            {
                "model": {"atoms": {}, "bonds": [], "next_atom_id": 0},
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.18.0",
            },
        )
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    parse_document(payload)

    def test_versions_before_v7_are_rejected(self) -> None:
        state = _canvas_state()
        for version in range(1, 7):
            with self.subTest(version=version):
                payload = {
                    "type": CHEMVAS_FILE_TYPE,
                    "version": version,
                    "state": state,
                }
                with self.assertRaises(ValueError):
                    parse_document(payload)
                with self.assertRaises(ValueError):
                    create_document(state, version=version)

    def test_create_document_rejects_unsupported_or_mismatched_versions(self) -> None:
        with self.assertRaises(ValueError):
            create_document(_canvas_state(), version=CANVAS_FILE_VERSION + 1)
        with self.assertRaises(ValueError):
            create_document(
                {"active_sheet_index": 0, "sheets": []}, version=CANVAS_FILE_VERSION
            )

    def test_create_document_reports_save_side_error_message(self) -> None:
        # The save path never produced this state from a file, so the failure
        # message must not claim the *file* is invalid.
        with self.assertRaisesRegex(ValueError, "Failed to save"):
            create_document(
                {"active_sheet_index": 0, "sheets": []}, version=CANVAS_FILE_VERSION
            )

    def test_write_and_read_document_round_trip_wrapped_payload(self) -> None:
        state = _canvas_state(
            _model_state(
                {
                    "0": {
                        "element": "C",
                        "x": 0.0,
                        "y": 0.0,
                        "color": "#000000",
                        "explicit_label": False,
                    }
                },
                [],
                1,
            )
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"

            written = write_snapshot(path, state, version=CANVAS_FILE_VERSION)
            loaded = read_snapshot(path)

        self.assertEqual(
            written.payload,
            {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.26.0",
                "state": state,
            },
        )
        self.assertEqual(loaded.payload, written.payload)
        self.assertEqual(loaded.state, state)

    def test_read_document_rejects_bond_tombstones(self) -> None:
        state = _canvas_state(
            _model_state(
                {
                    "0": {
                        "element": "C",
                        "x": 0.0,
                        "y": 0.0,
                        "color": "#000000",
                        "explicit_label": False,
                    },
                    "1": {
                        "element": "C",
                        "x": 10.0,
                        "y": 0.0,
                        "color": "#000000",
                        "explicit_label": False,
                    },
                },
                [
                    None,
                    {"a": 0, "b": 1, "order": 1, "style": "single", "color": "#000000"},
                ],
                2,
            )
        )
        payload = {
            "type": CHEMVAS_FILE_TYPE,
            "version": CANVAS_FILE_VERSION,
            "schema": 1,
            "min_reader": "0.18.0",
            "state": state,
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "legacy.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_snapshot(path)

    def test_write_document_rejects_bond_tombstones_at_current_version(self) -> None:
        state = _canvas_state(
            _model_state(
                {
                    "0": {
                        "element": "C",
                        "x": 0.0,
                        "y": 0.0,
                        "color": "#000000",
                        "explicit_label": False,
                    },
                    "1": {
                        "element": "C",
                        "x": 10.0,
                        "y": 0.0,
                        "color": "#000000",
                        "explicit_label": False,
                    },
                },
                [
                    None,
                    {"a": 0, "b": 1, "order": 1, "style": "single", "color": "#000000"},
                ],
                2,
            )
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"
            with self.assertRaises(ValueError):
                write_snapshot(path, state, version=CANVAS_FILE_VERSION)
            self.assertFalse(path.exists())

    def test_read_document_rejects_deep_json_without_leaking_recursion_error(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"
            path.write_text("[" * 20_000 + "0" + "]" * 20_000, encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
                read_snapshot(path)

    def test_read_document_rejects_invalid_utf8_without_leaking_decode_error(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"
            path.write_bytes(b"\xff\xfe\x00")

            with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
                read_snapshot(path)

    def test_read_document_rejects_overlong_json_integer_without_leaking_int_guard_error(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"
            payload = {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.18.0",
                "state": _canvas_state(
                    _model_state(
                        {
                            "0": {
                                "element": "C",
                                "x": "__HUGE_INT__",
                                "y": 0.0,
                                "color": "#000000",
                                "explicit_label": False,
                            }
                        },
                        [],
                        1,
                    )
                ),
            }
            path.write_text(
                json.dumps(payload).replace('"__HUGE_INT__"', "9" * 5000),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
                read_snapshot(path)

    def test_read_document_rejects_unsafe_decimal_float_token(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"
            payload = {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.18.0",
                "state": _canvas_state(
                    _model_state(
                        {
                            "0": {
                                "element": "C",
                                "x": "__UNSAFE_FLOAT__",
                                "y": 0.0,
                                "color": "#000000",
                                "explicit_label": False,
                            }
                        },
                        [],
                        1,
                    )
                ),
            }
            path.write_text(
                json.dumps(payload).replace('"__UNSAFE_FLOAT__"', "9007199254740990.5"),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
                read_snapshot(path)

    def test_parse_document_rejects_huge_numeric_coordinate_without_leaking_overflow_error(
        self,
    ) -> None:
        payload = {
            "type": CHEMVAS_FILE_TYPE,
            "version": CANVAS_FILE_VERSION,
            "schema": 1,
            "min_reader": "0.18.0",
            "state": _canvas_state(
                _model_state(
                    {
                        "0": {
                            "element": "C",
                            "x": int("9" * 4000),
                            "y": 0.0,
                            "color": "#000000",
                            "explicit_label": False,
                        }
                    },
                    [],
                    1,
                )
            ),
        }

        with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
            parse_document(payload)

    def test_parse_document_rejects_overlong_decimal_id_without_leaking_int_guard_error(
        self,
    ) -> None:
        payload = {
            "type": CHEMVAS_FILE_TYPE,
            "version": CANVAS_FILE_VERSION,
            "schema": 1,
            "min_reader": "0.18.0",
            "state": _canvas_state(
                _model_state(
                    {
                        "9" * 5000: {
                            "element": "C",
                            "x": 0.0,
                            "y": 0.0,
                            "color": "#000000",
                            "explicit_label": False,
                        }
                    },
                    [],
                    1,
                )
            ),
        }

        with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
            parse_document(payload)

    def test_write_document_is_atomic_and_preserves_file_on_failure(self) -> None:
        state = _canvas_state()

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"
            path.write_text("ORIGINAL", encoding="utf-8")

            with mock.patch(
                "chemvas.core.document_io.os.fsync", side_effect=OSError("disk full")
            ):
                with self.assertRaises(OSError):
                    write_snapshot(path, state, version=CANVAS_FILE_VERSION)

            self.assertEqual(path.read_text(encoding="utf-8"), "ORIGINAL")
            self.assertEqual(os.listdir(temp_dir), ["sample.json"])

    def test_atomic_write_text_preserves_existing_file_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "export.xyz"
            path.write_text("ORIGINAL", encoding="utf-8")

            with mock.patch(
                "chemvas.core.document_io.os.fsync", side_effect=OSError("disk full")
            ):
                with self.assertRaises(OSError):
                    atomic_write_text(path, "NEW")

            self.assertEqual(path.read_text(encoding="utf-8"), "ORIGINAL")
            self.assertEqual(os.listdir(temp_dir), ["export.xyz"])

    def test_atomic_write_via_temp_uses_unique_sibling_temp_path_per_call(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"
            temp_paths: list[Path] = []

            def writer(tmp: Path) -> None:
                temp_paths.append(tmp)
                tmp.write_text(f"write {len(temp_paths)}", encoding="utf-8")

            atomic_write_via_temp(path, writer)
            atomic_write_via_temp(path, writer)

            self.assertEqual(len(temp_paths), 2)
            self.assertNotEqual(temp_paths[0], temp_paths[1])
            for tmp in temp_paths:
                self.assertEqual(tmp.parent.resolve(), path.parent.resolve())
                self.assertTrue(tmp.name.startswith(".chemvas-"))
                self.assertTrue(tmp.name.isascii())
                self.assertLess(len(tmp.name), 64)
                self.assertTrue(tmp.name.endswith(".tmp"))
                self.assertFalse(tmp.exists())
            self.assertEqual(path.read_text(encoding="utf-8"), "write 2")
            self.assertEqual(os.listdir(temp_dir), ["sample.json"])

    def test_atomic_write_via_temp_fsyncs_write_capable_handle(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.json"

            def assert_write_capable(fd: int) -> None:
                self.assertEqual(os.write(fd, b""), 0)

            with mock.patch(
                "chemvas.core.document_io.os.fsync", side_effect=assert_write_capable
            ) as fsync:
                atomic_write_text(path, "NEW")

            fsync.assert_called_once()
            self.assertEqual(path.read_text(encoding="utf-8"), "NEW")

    def test_atomic_write_via_temp_preserves_existing_permission_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shared.json"
            path.write_text("ORIGINAL", encoding="utf-8")
            os.chmod(path, 0o664)
            original_mode = stat.S_IMODE(path.stat().st_mode)

            atomic_write_text(path, "NEW")

            self.assertEqual(stat.S_IMODE(path.stat().st_mode), original_mode)
            self.assertEqual(path.read_text(encoding="utf-8"), "NEW")

    def test_pinned_output_rechecks_alias_after_staging(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second, alias = (
                root / name for name in ("a.svg", "b.svg", "out.svg")
            )
            first.write_bytes(b"same")
            second.write_bytes(b"same")
            try:
                alias.symlink_to(first)
            except OSError as exc:
                self.skipTest(str(exc))
            path = PinnedOutputPath.pin(str(alias), str(first.resolve()))

            def writer(tmp: Path) -> None:
                tmp.write_bytes(b"ours")
                alias.unlink()
                alias.symlink_to(second)

            with self.assertRaises(DocumentChangedOnDiskError):
                atomic_write_via_temp(path, writer)
            self.assertEqual(first.read_bytes(), b"same")
            self.assertEqual(second.read_bytes(), b"same")
            self.assertEqual(set(root.iterdir()), {first, second, alias})

    def test_pinned_output_does_not_adopt_a_later_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "out.mol"
            for initial in (None, b"original"):
                with self.subTest(initial=initial):
                    if initial is not None:
                        target.write_bytes(initial)
                    path = PinnedOutputPath.pin(str(target), str(target.resolve()))
                    target.write_bytes(b"external")
                    forwarded = PinnedOutputPath.pin(path, str(target.resolve()))
                    with self.assertRaises(DocumentChangedOnDiskError):
                        atomic_write_text(forwarded, "ours")
                    self.assertEqual(target.read_bytes(), b"external")

    def test_absent_baseline_uses_exclusive_publication(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "out.cdxml"
            publish = document_io._publish_new_file

            def race(staging: Path, output: Path) -> None:
                output.write_bytes(b"external")
                publish(staging, output)

            with (
                mock.patch.object(document_io, "_publish_new_file", side_effect=race),
                self.assertRaises(DocumentChangedOnDiskError),
            ):
                atomic_write_via_temp(
                    target,
                    lambda tmp: tmp.write_bytes(b"ours"),
                    baseline=DiskBaseline(None),
                )
            self.assertEqual(target.read_bytes(), b"external")
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_atomic_write_via_temp_refuses_change_made_while_writing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shared.cdxml"
            path.write_bytes(b"ORIGINAL")
            baseline = DiskBaseline(hashlib.sha256(b"ORIGINAL").hexdigest())

            def writer(tmp: Path) -> None:
                # Another program saves after the caller's check, while the
                # staged bytes are still being produced.
                path.write_bytes(b"EXTERNAL")
                tmp.write_bytes(b"OURS")

            with self.assertRaises(DocumentChangedOnDiskError):
                atomic_write_via_temp(path, writer, baseline=baseline)

            self.assertEqual(path.read_bytes(), b"EXTERNAL")
            self.assertEqual(os.listdir(temp_dir), ["shared.cdxml"])

    def test_atomic_write_via_temp_refuses_file_created_after_absent_baseline(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "new.cdxml"

            def writer(tmp: Path) -> None:
                path.write_bytes(b"EXTERNAL")
                tmp.write_bytes(b"OURS")

            with self.assertRaises(DocumentChangedOnDiskError):
                atomic_write_via_temp(path, writer, baseline=DiskBaseline(None))

            self.assertEqual(path.read_bytes(), b"EXTERNAL")

    def test_atomic_write_via_temp_replaces_when_baseline_still_matches(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shared.cdxml"
            path.write_bytes(b"ORIGINAL")
            baseline = DiskBaseline(hashlib.sha256(b"ORIGINAL").hexdigest())

            atomic_write_via_temp(
                path, lambda tmp: tmp.write_bytes(b"OURS"), baseline=baseline
            )

            self.assertEqual(path.read_bytes(), b"OURS")


class DocumentNumberBoundsTest(unittest.TestCase):
    def test_reading_rejects_numbers_past_either_decimal_bound(self) -> None:
        # Decimal fails in two different places. The constructor refuses an
        # exponent it cannot represent at all; a value inside that bound but
        # past the arithmetic context's limit constructs quietly and raises the
        # first time it goes through an arithmetic operation -- here the abs()
        # in the range check. Both are ArithmeticError and neither is a
        # ValueError, so a reader that lets either through hands its caller a
        # traceback instead of the one exception it promises.
        payload = json.dumps(
            {
                "type": CHEMVAS_FILE_TYPE,
                "version": CANVAS_FILE_VERSION,
                "schema": 1,
                "min_reader": "0.18.0",
                "state": _canvas_state(),
            }
        )
        # Key the replacement to the setting: a bare "18.0" first matches
        # inside the min_reader string, which is refused before any number.
        bond_length = '"bond_length_px": 18.0'
        self.assertIn(bond_length, payload)

        for exponent in (
            "1e1000",
            "1e999999",
            "1e1000000",
            "1e999999999",
            "1e99999999999999999999",
        ):
            with self.subTest(exponent=exponent):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "oversized.json"
                    path.write_text(
                        payload.replace(bond_length, f'"bond_length_px": {exponent}'),
                        encoding="utf-8",
                    )

                    with self.assertRaisesRegex(ValueError, "Invalid Chemvas file"):
                        read_snapshot(path)

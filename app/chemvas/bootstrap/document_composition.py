from __future__ import annotations

import argparse
import hashlib
import stat
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from chemvas.bootstrap.document_cli_shared import (
    encode_cli_document,
    json_text,
    offscreen_application,
    offscreen_document_scene,
    read_json_request,
)
from chemvas.core.document_io import atomic_create_bytes, validate_output_path_text
from chemvas.domain.document import (
    CANVAS_FILE_VERSION,
    MAX_DOCUMENT_BYTES,
    MAX_IMAGE_BYTES,
    build_normalized_document_payload,
)
from chemvas.domain.isotopes import parse_isotope_label
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.document_composition import (
    compose_document,
    verify_composed_molecules,
)

if TYPE_CHECKING:
    from chemvas.ui.scene.scene_render_context import SceneRenderContext

MAX_COMPOSITION_BYTES = 1024 * 1024


def run(argv: list[str]) -> int:
    parser = _argument_parser()
    args = parser.parse_args(argv)
    try:
        request = Path(args.composition)
        output = Path(validate_output_path_text(args.output))
        _validate_request(request)
        _validate_output(output)
        composition = _read_composition(request)
        if isinstance(composition, dict) and composition.get("molecules"):
            # Candidate scoring opens a scene per drawing; share one application.
            with offscreen_application(command="compose-document"):
                report = _compose(request, output, composition)
        else:
            report = _compose(request, output, composition)
        sys.stdout.write(json_text(report))
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(2, f"chemvas: error: {exc}\n")
    return 2


def _compose(request: Path, output: Path, composition: object) -> dict[str, object]:
    result = compose_document(
        composition,
        image_source_reader=lambda source: _read_image_source(request.parent, source),
        show_isolated_carbons=True,
        depiction_scorer=_layout_warning_count,
    )
    state = result.state
    _clear_group_labels(state)
    payload = cast(
        "dict[str, Any]",
        build_normalized_document_payload(state, CANVAS_FILE_VERSION),
    )
    output_bytes = encode_cli_document(
        payload, max_bytes=MAX_DOCUMENT_BYTES, description="document"
    )
    if result.molecules:
        # Check the molecules again as they are read back from the file, both
        # as stored and as painted: rendering can move crowded branches.
        written = parse_cdxml_document(output_bytes).state
        verify_composed_molecules(written, result.molecules)
        with offscreen_document_scene(written, command="compose-document") as context:
            shown = dict(context.state.display_atom_positions or {})
        verify_composed_molecules(written, result.molecules, shown_positions=shown)
    atomic_create_bytes(output, output_bytes)
    model = cast("dict[str, object]", state["model"])
    report: dict[str, object] = {
        "format": "chemvas-document-composition-report",
        "version": 1,
        "composition": str(request),
        "output": str(output),
        "output_sha256": hashlib.sha256(output_bytes).hexdigest(),
        "chemvas_document_version": CANVAS_FILE_VERSION,
        "atom_count": len(cast("dict[object, object]", model["atoms"])),
        "bond_count": len(cast("list[object]", model["bonds"])),
        "image_count": len(cast("list[object]", state.get("images", []))),
        "written": True,
    }
    if isinstance(composition, dict) and "molecules" in composition:
        report["molecules"] = [molecule.report() for molecule in result.molecules]
    return report


def _layout_warning_count(state: dict[str, Any]) -> int:
    """Score one candidate molecule drawing with the layout checker.

    Marks are spaced as in the written document first. Sheet containment is
    ignored because the final placement is chosen separately.
    """
    with offscreen_document_scene(state, command="compose-document") as context:
        from chemvas.ui.export.layout_qa_service import check_scene_layout

        _space_marks(state, context)
        report = check_scene_layout(context)
    counts = cast("dict[str, int]", report["counts"])
    return cast("int", report["warning_count"]) - counts.get("outside-sheet", 0)


def _mark_candidates(state: dict[str, Any]) -> list[int]:
    atoms = state["model"]["atoms"]
    marks = state["marks"]
    counts = Counter(mark["atom_id"] for mark in marks)
    return [
        index
        for index, mark in enumerate(marks)
        if len(element := atoms[mark["atom_id"]]["element"]) > 1
        or (element == "O" and mark["kind"] == "minus" and counts[mark["atom_id"]] == 1)
    ]


def _clear_group_labels(state: dict[str, Any]) -> None:
    """Adjust only the freshly generated composition marks before encoding."""
    if not _mark_candidates(state):
        return
    with offscreen_document_scene(state, command="compose-document") as context:
        _space_marks(state, context)


def _space_marks(state: dict[str, Any], context: SceneRenderContext) -> None:
    """Move new marks off multicharacter labels in an open document scene."""
    candidates = _mark_candidates(state)
    if not candidates:
        return

    from PyQt6.QtGui import QPainterPathStroker

    from chemvas.ui.canvas.graphics_items import note_paint_scene_path
    from chemvas.ui.scene.scene_geometry import mark_clearance_shift

    atoms = state["model"]["atoms"]
    marks = state["marks"]
    counts = Counter(mark["atom_id"] for mark in marks)
    padding = QPainterPathStroker()
    padding.setWidth(1.0)
    labels = context.state.atom_graphics_state.atom_items
    items = context.state.scene_items("mark_items")
    for index in candidates:
        mark = marks[index]
        atom_id = mark["atom_id"]
        atom = atoms[atom_id]
        label = labels.get(atom_id)
        if label is None:
            continue
        item = items[index]
        ink = label.export_scene_bounding_rect()
        symbol = item.export_scene_bounding_rect()
        if ink.isEmpty() or symbol.isEmpty():
            continue

        dx, dy = mark["dx"], mark["dy"]
        oxygen = atom["element"] == "O"
        above_mass = (
            dy < 0
            and counts[atom_id] == 1
            and mark["kind"] in {"plus", "minus"}
            and parse_isotope_label(atom["element"]) is not None
        )
        gap = 2.5 if above_mass else 1.0
        box = ink.adjusted(-gap, -gap, gap, gap)
        if not oxygen and not (above_mass and dx == 0) and not box.intersects(symbol):
            continue

        shifts = []
        if above_mass:
            # Prefer a flank of the base letter to stacking signs on digits.
            vertical = atom["y"] - symbol.center().y()
            shifts.extend(
                [
                    (ink.right() + 1.5 - symbol.left(), vertical),
                    (ink.left() - 1.5 - symbol.right(), vertical),
                ]
            )
        elif oxygen and dx == 0 and dy > 0:
            # A centered minus underneath O reads as an underline.
            shifts.append(
                (box.right() - symbol.left(), ink.top() - symbol.center().y())
            )
        radial = mark_clearance_shift(box, symbol, dx, dy)
        shifts.append(radial)
        if above_mass:
            # When both flanks and the original ray are occupied, try
            # the other open axis before falling back to owner clearance.
            shifts.append(
                (atom["x"] - symbol.center().x(), box.bottom() - symbol.top())
            )
        for sx, sy in shifts:
            if oxygen or above_mass:
                # The empty corners of a plus sign can straddle diagonal bonds.
                glyph = note_paint_scene_path(item).translated(sx, sy)
                target = glyph.united(padding.createStroke(glyph))
                if any(
                    other is not label and other is not item
                    for other in context.scene.items(target)
                ):
                    continue
            break
        else:
            if not above_mass or not ink.intersects(symbol):
                continue
            sx, sy = radial
        mark.update(
            dx=dx + sx,
            dy=dy + sy,
            x=atom["x"] + (dx + sx),
            y=atom["y"] + (dy + sy),
        )
        # Keep subsequent scene collision queries current.
        item.moveBy(sx, sy)


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chemvas",
        description="Create a canonical Chemvas document from a strict composition.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    compose = subparsers.add_parser(
        "compose-document",
        help="create a new canonical .cdxml document",
    )
    compose.add_argument("composition", help="input composition v1, v2 or v3 JSON file")
    compose.add_argument("--output", required=True, help="new .cdxml output path")
    return parser


def _read_composition(path: Path) -> object:
    _, request = read_json_request(
        path,
        max_bytes=MAX_COMPOSITION_BYTES,
        limit_message=f"composition exceeds the {MAX_COMPOSITION_BYTES}-byte limit",
        invalid_message="Invalid Chemvas composition JSON file.",
    )
    return request


def _read_image_source(base_directory: Path, source: str) -> bytes:
    path = Path(source)
    if not path.is_absolute():
        path = base_directory / path
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise ValueError("Image source must use the .png, .jpg, or .jpeg extension.")
    source_stat = path.stat()
    if not stat.S_ISREG(source_stat.st_mode):
        raise ValueError(f"Image source must be a regular file: {path}")
    if source_stat.st_size > MAX_IMAGE_BYTES:
        raise ValueError("Image source exceeds the 16 MiB byte limit.")
    with path.open("rb") as stream:
        data = stream.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image source exceeds the 16 MiB byte limit.")
    return data


def _validate_request(path: Path) -> None:
    if path.suffix.lower() != ".json":
        raise ValueError("composition input must use the .json filename extension")
    if not path.is_file():
        raise ValueError(f"composition does not exist: {path}")


def _validate_output(path: Path) -> None:
    if path.suffix.lower() != ".cdxml":
        raise ValueError("output must use the .cdxml filename extension")
    if path.exists() or path.is_symlink():
        raise ValueError(f"output path already exists: {path}")
    if not path.parent.is_dir():
        raise ValueError(f"output parent directory does not exist: {path.parent}")


__all__ = ["MAX_COMPOSITION_BYTES", "run"]

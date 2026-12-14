from __future__ import annotations

import argparse
import hashlib
import stat
import sys
from pathlib import Path
from typing import Any, cast

from chemvas.bootstrap.document_cli_shared import (
    encode_cli_document,
    json_text,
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
from chemvas.features.document_composition import compose_document_state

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
        state = compose_document_state(
            composition,
            image_source_reader=lambda source: _read_image_source(
                request.parent, source
            ),
            show_isolated_carbons=True,
        )
        _clear_group_labels(state)
        payload = cast(
            "dict[str, Any]",
            build_normalized_document_payload(state, CANVAS_FILE_VERSION),
        )
        output_bytes = encode_cli_document(
            payload, max_bytes=MAX_DOCUMENT_BYTES, description="document"
        )
        atomic_create_bytes(output, output_bytes)
        model = cast("dict[str, object]", state["model"])
        report = {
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
        sys.stdout.write(json_text(report))
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(2, f"chemvas: error: {exc}\n")
    return 2


def _clear_group_labels(state: dict[str, Any]) -> None:
    atoms = state["model"]["atoms"]
    marks = state["marks"]
    candidates = [
        index
        for index, mark in enumerate(marks)
        if len(atoms[mark["atom_id"]]["element"]) > 1
    ]
    if not candidates:
        return

    with offscreen_document_scene(state, command="compose-document") as context:
        labels = context.state.atom_graphics_state.atom_items
        items = context.state.scene_items("mark_items")
        for index in candidates:
            mark = marks[index]
            atom_id = mark["atom_id"]
            label = labels.get(atom_id)
            if label is None:
                continue
            ink = label.export_scene_bounding_rect()
            symbol = items[index].export_scene_bounding_rect()
            if ink.isEmpty() or symbol.isEmpty():
                continue

            # Leave one scene pixel between painted bounds. Along the original
            # ray, separation on either axis suffices, so take the first exit.
            box = ink.adjusted(-1.0, -1.0, 1.0, 1.0)
            if not box.intersects(symbol):
                continue
            dx, dy = mark["dx"], mark["dy"]
            exits = []
            if dx:
                left = box.left() - symbol.right()
                right = box.right() - symbol.left()
                exits.append((right if dx > 0 else left) / dx)
            if dy:
                top = box.top() - symbol.bottom()
                bottom = box.bottom() - symbol.top()
                exits.append((bottom if dy > 0 else top) / dy)
            scale = 1.0 + min(exits)
            atom = atoms[atom_id]
            mark.update(
                dx=dx * scale,
                dy=dy * scale,
                x=atom["x"] + dx * scale,
                y=atom["y"] + dy * scale,
            )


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
    compose.add_argument("composition", help="input composition v1 or v2 JSON file")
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

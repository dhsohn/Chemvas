from __future__ import annotations

import argparse
import math
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from chemvas.bootstrap.document_cli_shared import (
    MAX_DOCUMENT_BYTES,
    MAX_GRAPHICS_RECORDS,
    graphics_record_count,
    json_text,
    offscreen_document_scene,
    read_json_request,
    sha256_hex,
)
from chemvas.core.document_io import atomic_create_bytes, validate_output_path_text
from chemvas.features.cdxml_render_preprocessing import native_annotation_render_state
from chemvas.features.document_files import read_exact_document
from chemvas.features.export import (
    MAX_CDXML_CONSUMER_BYTES,
    CdxmlLabelBindings,
    CdxmlTextLayoutReference,
    parse_cdxml_text_layout_reference,
    read_cdxml_label_bindings,
)
from chemvas.ui.export.export_guard_service import (
    MAX_RASTER_DIMENSION_PIXELS,
    MAX_RASTER_PIXELS,
    MAX_VECTOR_DIMENSION_POINTS,
    validate_export_budget,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


MAX_OUTPUT_BYTES = 64 * 1024 * 1024
PNG_DPI_CHOICES = (150, 300, 600, 1200)


@dataclass(frozen=True)
class _RenderedDocument:
    content: bytes
    width_points: float
    height_points: float
    width_pixels: int | None
    height_pixels: int | None
    font_readability: dict[str, object] | None = None


def run(argv: list[str]) -> int:
    parser = _argument_parser()
    args = parser.parse_args(argv)
    try:
        # add_subparsers(required=True) with one registered subparser: argparse
        # has already exited for a missing or unknown command.
        sidecar = args.cdxml_label_bindings
        report = _render_document(
            Path(args.document),
            output=Path(validate_output_path_text(args.output)),
            background=str(args.background),
            dpi=int(args.dpi),
            width_mm=args.width_mm,
            max_height_mm=args.max_height_mm,
            min_font_pt=args.min_font_pt,
            label_bindings=None if sidecar is None else Path(sidecar),
            layout_reference=(
                Path(args.cdxml_layout_reference)
                if args.cdxml_layout_reference is not None
                else None
            ),
        )
        sys.stdout.write(json_text(report))
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(2, f"chemvas: error: {exc}\n")
    return 2


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chemvas",
        description="Render a Chemvas document without opening a desktop window.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    render_parser = subparsers.add_parser(
        "render-document",
        help="render a .cdxml document to a new SVG, PDF, PNG, or CDXML file",
    )
    render_parser.add_argument("document", help="input .cdxml document")
    render_parser.add_argument(
        "--output",
        required=True,
        help="new non-overwriting .svg, .pdf, .png, or .cdxml output path",
    )
    render_parser.add_argument(
        "--background",
        choices=("white", "transparent"),
        default="white",
        help="output background (default: white)",
    )
    render_parser.add_argument(
        "--dpi",
        choices=PNG_DPI_CHOICES,
        default=300,
        type=int,
        help="PNG/PDF resolution; SVG ignores this value (default: 300)",
    )
    render_parser.add_argument(
        "--width-mm",
        type=_positive_finite_number,
        help="physical output width in mm, preserving aspect ratio (default: bond sizing)",
    )
    render_parser.add_argument(
        "--max-height-mm",
        type=_positive_finite_number,
        help="reject output taller than this height in mm; never shrink to fit",
    )
    render_parser.add_argument(
        "--min-font-pt",
        type=_positive_finite_number,
        help="SVG/PNG only: reject glyphs below this final point size, including scripts",
    )
    render_parser.add_argument(
        "--cdxml-label-bindings",
        metavar="SIDECAR",
        help=(
            "CDXML only: strict JSON sidecar stating the meaning of Ar/H-identifier "
            "atom labels, bound to the exact input bytes by SHA-256"
        ),
    )
    render_parser.add_argument(
        "--cdxml-layout-reference",
        metavar="SIDECAR",
        help="CDXML only: measured consumer text bounds for explicitly selected notes",
    )
    return parser


def _positive_finite_number(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive finite number") from exc
    if not math.isfinite(number) or number <= 0.0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return number


def _render_document(
    source: Path,
    *,
    output: Path,
    background: str,
    dpi: int,
    width_mm: float | None = None,
    max_height_mm: float | None = None,
    min_font_pt: float | None = None,
    label_bindings: Path | None = None,
    layout_reference: Path | None = None,
) -> dict[str, object]:
    output_format = _validate_paths(source, output)
    if output_format in {"pdf", "cdxml"} and min_font_pt is not None:
        raise ValueError("--min-font-pt supports SVG and PNG output only")
    if label_bindings is not None:
        if output_format != "cdxml":
            raise ValueError("--cdxml-label-bindings supports CDXML output only")
        if not label_bindings.is_file():
            raise ValueError(f"label bindings sidecar does not exist: {label_bindings}")
    if layout_reference is not None and output_format != "cdxml":
        raise ValueError("--cdxml-layout-reference supports CDXML output only")
    # One read: the digest, the label-binding check and the rendered state all
    # come from these bytes, so a file replaced mid-command is never re-read.
    document = read_exact_document(
        source,
        max_bytes=MAX_DOCUMENT_BYTES,
        preprocess_for_render=output_format != "cdxml",
    ).document
    bindings: CdxmlLabelBindings | None = None
    if label_bindings is not None:
        bindings = _read_label_bindings(label_bindings, document.source_sha256)
    layout = (
        _read_layout_reference(
            layout_reference,
            document.source_sha256,
            export_options={
                "format": output_format,
                "scope": "sheet",
                "sizing": "bond",
                "background": background,
                "dpi": dpi,
                "width_mm": width_mm,
                "max_height_mm": max_height_mm,
                "min_font_pt": min_font_pt,
            },
            label_bindings_sha256=bindings.sidecar_sha256
            if bindings is not None
            else None,
        )
        if layout_reference is not None
        else None
    )
    state = document.state
    if output_format != "cdxml":
        state = native_annotation_render_state(state)
    graphics_records = graphics_record_count(cast("Mapping[str, object]", state))
    if graphics_records > MAX_GRAPHICS_RECORDS:
        raise ValueError(
            "input document exceeds the "
            f"{MAX_GRAPHICS_RECORDS}-graphics-record render limit"
        )

    rendered = _render_offscreen(
        state,
        output_format=output_format,
        background=background,
        dpi=dpi,
        width_mm=width_mm,
        max_height_mm=max_height_mm,
        min_font_pt=min_font_pt,
        label_bindings=bindings,
        layout_reference=layout,
    )
    atomic_create_bytes(output, rendered.content)
    output_sha256 = sha256_hex(rendered.content)
    report: dict[str, object] = {
        "format": "chemvas-document-render-report",
        "version": 1,
        "source": str(source),
        "source_sha256": document.source_sha256,
        "chemvas_document_version": int(document.payload["version"]),
        "output": str(output),
        "output_format": output_format,
        "output_sha256": output_sha256,
        "output_bytes": len(rendered.content),
        "written": True,
        "background": background,
        "dpi": dpi if output_format in {"png", "pdf"} else None,
        "width_points": _report_number(rendered.width_points),
        "height_points": _report_number(rendered.height_points),
        "width_pixels": rendered.width_pixels,
        "height_pixels": rendered.height_pixels,
        "graphics_records": graphics_records,
    }
    if rendered.font_readability is not None:
        report["font_readability"] = rendered.font_readability
    if bindings is not None:
        report["cdxml_label_bindings"] = {
            "sidecar": str(label_bindings),
            **bindings.report(),
        }
    if layout is not None:
        report["cdxml_layout_reference"] = {
            "sidecar": str(layout_reference),
            **layout.report(),
        }
    return report


def _read_layout_reference(
    path: Path,
    source_sha256: str | None,
    *,
    export_options: dict[str, Any],
    label_bindings_sha256: str | None,
) -> CdxmlTextLayoutReference:
    if source_sha256 is None:
        raise ValueError("CDXML layout reference requires a source document digest")
    raw, payload = read_json_request(
        path,
        max_bytes=1024 * 1024,
        limit_message="CDXML layout reference exceeds the byte limit",
        invalid_message="CDXML layout reference is not strict JSON",
    )
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("consumer_file"), str)
        or not payload["consumer_file"]
    ):
        raise ValueError("CDXML layout reference consumer_file must be a path")
    consumer = path.parent / payload["consumer_file"]
    with consumer.open("rb") as stream:
        content = stream.read(MAX_CDXML_CONSUMER_BYTES + 1)
    return parse_cdxml_text_layout_reference(
        payload,
        consumer_xml=content,
        source_sha256=source_sha256,
        reference_sha256=sha256_hex(raw),
        export_options=export_options,
        label_bindings_sha256=label_bindings_sha256,
    )


def _read_label_bindings(path: Path, source_sha256: str | None) -> CdxmlLabelBindings:
    return read_cdxml_label_bindings(path, source_sha256)


def _validate_paths(source: Path, output: Path) -> str:
    if source.suffix.lower() != ".cdxml":
        raise ValueError("input must use the .cdxml filename extension")
    if not source.is_file():
        raise ValueError(f"input document does not exist: {source}")
    output_format = output.suffix.lower().removeprefix(".")
    if output_format not in {"svg", "pdf", "png", "cdxml"}:
        raise ValueError(
            "output must use the .svg, .pdf, .png, or .cdxml filename extension"
        )
    if output.exists() or output.is_symlink():
        raise ValueError(f"output path already exists: {output}")
    if not output.parent.is_dir():
        raise ValueError(f"output parent directory does not exist: {output.parent}")
    return output_format


def _render_offscreen(
    state: dict[str, Any],
    *,
    output_format: str,
    background: str,
    dpi: int,
    width_mm: float | None = None,
    max_height_mm: float | None = None,
    min_font_pt: float | None = None,
    label_bindings: CdxmlLabelBindings | None = None,
    layout_reference: CdxmlTextLayoutReference | None = None,
) -> _RenderedDocument:
    with offscreen_document_scene(state, command="render-document") as context:
        from chemvas.ui.export.figure_export_service import FigureExportService

        groups = (
            _restore_cli_groups(state, context) if output_format == "cdxml" else None
        )
        service = FigureExportService(context, groups=groups)
        with tempfile.TemporaryDirectory(prefix="chemvas-render-document-") as raw_tmp:
            rendered_path = Path(raw_tmp) / f"rendered.{output_format}"
            plan = service.export_figure(
                str(rendered_path),
                fmt=output_format,
                scope="sheet",
                dpi=dpi,
                background=background,
                sizing="bond",
                target_width_mm=width_mm,
                max_height_mm=max_height_mm,
                label_bindings=label_bindings,
                layout_reference=layout_reference,
            )
            rendered_size = rendered_path.stat().st_size
            if rendered_size > MAX_OUTPUT_BYTES:
                raise ValueError(
                    f"rendered output exceeds the {MAX_OUTPUT_BYTES}-byte limit"
                )
            content = rendered_path.read_bytes()
        output_plan = plan
        width_pixels: int | None = None
        height_pixels: int | None = None
        font_readability: dict[str, object] | None = None

        if output_format != "cdxml":
            # The exporter checked all limits before painting, including native PDF
            # height rounding. Reuse its exact plan for dimensions and readability.
            width_pixels, height_pixels = validate_export_budget(
                plan, output_format=output_format, dpi=dpi
            )
            if output_format == "pdf":
                from chemvas.ui.export.export_vector import pdf_page_size

                page_size = pdf_page_size(plan).sizePoints()
                output_plan = replace(
                    plan,
                    out_w_pt=float(page_size.width()),
                    out_h_pt=float(page_size.height()),
                )
            if min_font_pt is not None:
                from chemvas.ui.export.export_readability_service import (
                    assess_export_readability,
                )

                font_readability = assess_export_readability(
                    context,
                    plan,
                    minimum_font_pt=min_font_pt,
                    output_format=output_format,
                    dpi=dpi,
                    width_pixels=width_pixels,
                    height_pixels=height_pixels,
                )

        return _RenderedDocument(
            content=content,
            width_points=float(output_plan.out_w_pt),
            height_points=float(output_plan.out_h_pt),
            width_pixels=width_pixels,
            height_pixels=height_pixels,
            font_readability=font_readability,
        )


def _restore_cli_groups(
    state: dict[str, Any],
    context: Any,
) -> dict[int, Any]:
    from chemvas.features.groups import restored_groups
    from chemvas.ui.canvas.canvas_document_state import GROUP_COLLECTION_STATES

    records = state.get("groups") or []
    if not records:
        return {}
    item_lists: dict[str, list[int]] = {}
    for key, name in GROUP_COLLECTION_STATES.items():
        item_lists[key] = list(context.state.document_collection(name).order)
    groups_list = restored_groups(records, context.model.atoms, item_lists)
    result: dict[int, Any] = {}
    for gid, group in enumerate(groups_list, start=1):
        result[gid] = group
    return result


def _report_number(value: float) -> float:
    return round(value, 6)


__all__ = [
    "MAX_OUTPUT_BYTES",
    "MAX_RASTER_DIMENSION_PIXELS",
    "MAX_RASTER_PIXELS",
    "MAX_VECTOR_DIMENSION_POINTS",
    "PNG_DPI_CHOICES",
    "run",
]

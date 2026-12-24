"""Preflight Chemvas .cdxml figures for publication without modifying inputs.

Usage:
    python examples/publication_preflight.py FILE.cdxml [FILE...] \\
        --output-dir NEW [--width-mm 84] [--min-font-pt 6] [--max-height-mm N]

Each figure is inspected independently in input order using Chemvas's public
CLI (`check-layout` and `render-document` to SVG with `--min-font-pt 1e-9` for
measurement only). Writes distinct relative SVGs (`001.svg`, `002.svg`, ...)
and `report.json` into the new exclusive `--output-dir`, and prints identical
JSON to stdout. Never deletes files: if a figure fails during or after
rendering, an unverified orphan SVG may remain in `--output-dir`.

Exit codes:
    0  All figures passed preflight checks.
    1  No errors, but one or more figures need review.
    2  One or more figure errors, or an invocation/output error.

Limits:
    Checks deterministic Chemvas layout warnings, rendered SVG height, and
    resolved visible glyph em sizes only. Does not evaluate chemical validity,
    stereochemistry, aesthetic quality, or text embedded inside raster images.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

COMMAND_TIMEOUT_SECONDS = 60
DEFAULT_WIDTH_MM = 84.0
DEFAULT_MIN_FONT_PT = 6.0
PROBE_MIN_FONT_PT = 1e-9
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_SVG_MM_RE = re.compile(
    r"([+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)mm"
)

NO_VISIBLE_TEXT_NOTE = (
    "No visible text glyphs were found. The value of minimum_font_pt is null "
    "(valid for graphics-only figures, as text inside raster images is not measured)."
)
MEASURED_TEXT_NOTE = (
    "Measured smallest resolved visible glyph em size at target output width."
)
PREFLIGHT_LIMITS: tuple[str, ...] = (
    (
        "Checks deterministic Chemvas layout warnings, rendered SVG height, "
        "and resolved visible glyph em sizes only."
    ),
    (
        "Does not assess chemical validity, stereochemistry, semantic label "
        "ownership, or aesthetic quality."
    ),
    (
        "Does not measure text embedded inside raster images, non-font paths, "
        "or decoration strokes. The layout check also omits non-checked item pairs."
    ),
)
_LAYOUT_CUES: dict[str, str] = {
    "outside-sheet": (
        "Move or scale the flagged items inside the sheet bounds "
        "(or enlarge the sheet)."
    ),
    "text-text-overlap": (
        "Separate the overlapping text items or shorten/wrap their text."
    ),
    "atom-bond-overlap": (
        "Adjust the atom label or nearby bond geometry so the label clears "
        "non-incident bonds."
    ),
    "bond-bond-overlap": (
        "Adjust atom coordinates or bond angles to eliminate overlapping bonds."
    ),
    "charge-atom-overlap": (
        "Offset the attached charge mark away from the overlapping atom label."
    ),
    "charge-bond-overlap": (
        "Reposition the attached charge mark so it clears nearby molecular bonds."
    ),
    "arrow-structure-overlap": (
        "Increase spacing between the reaction arrow and adjacent structures "
        "or shorten the arrow."
    ),
    "text-arrow-overlap": (
        "Move the note or arrow label farther from the arrow or line stroke."
    ),
    "text-bond-overlap": "Move the text item away from molecular bonds.",
    "text-shape-border-overlap": (
        "Reposition the text or resize the shape so the text clears the border."
    ),
    "obscured-bond": (
        "The atom label hides most of its own bond. For a hydride label such as "
        "NH2 or OH, omit explicit_label or type it as H2N or HO; otherwise "
        "lengthen the bond."
    ),
    "overvalent-atom": (
        "Check the bond orders, formal charge and element of the flagged atom."
    ),
    "uneven-bond-length": (
        "Move a bond endpoint so the bond is drawn near the typical length."
    ),
}


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _require_positive_finite(value: object, label: str) -> float:
    if not isinstance(value, bool) and isinstance(value, int | float):
        try:
            number = float(value)
        except OverflowError:
            pass
        else:
            if math.isfinite(number) and number > 0.0:
                return number
    raise ValueError(f"{label} must be a positive finite number")


def _positive_finite_arg(raw: str) -> float:
    try:
        number = float(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive finite number") from exc
    if not math.isfinite(number) or number <= 0.0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return number


def _format_item(item: object) -> str:
    if not isinstance(item, dict):
        return str(item)
    kind = str(item.get("kind", "item"))
    details = [
        f"{key}={value}" for key, value in item.items() if key not in {"kind", "script"}
    ]
    label = f"{kind} {' '.join(details)}" if details else kind
    return f"{label} (script)" if item.get("script") is True else label


def _format_bounds(bounds: object) -> str:
    if (
        isinstance(bounds, list)
        and len(bounds) == 4
        and all(_is_finite_number(value) for value in bounds)
    ):
        x, y, w, h = bounds
        return f" (bounds x={x:.1f}, y={y:.1f}, w={w:.1f}, h={h:.1f})"
    return ""


def _layout_guidance(code: str, items: object, bounds: object) -> str:
    cue = _LAYOUT_CUES.get(
        code,
        "Adjust placement or spacing of the flagged items in the source document.",
    )
    target = ""
    if isinstance(items, list) and items:
        names = ", ".join(_format_item(item) for item in items)
        target = f" Check: {names}{_format_bounds(bounds)}."
    elif bounds_text := _format_bounds(bounds):
        target = f" Check{bounds_text}."
    return f"{cue}{target} Re-run check-layout after editing."


def _font_guidance(
    *,
    width_mm: float,
    height_mm: float,
    min_font_pt: float,
    max_height_mm: float | None,
    minimum_font_pt: float,
    minimum_witness: dict[str, object],
) -> tuple[float | None, str]:
    witness_desc = _format_item(minimum_witness)
    raw_width = width_mm * (min_font_pt / minimum_font_pt)
    scaled_width = raw_width * 10.0 - 1e-12
    if not math.isfinite(scaled_width):
        return None, (
            f"Enlarge the source font on {witness_desc} or make the drawing "
            "more compact horizontally (the estimated --width-mm needed exceeds "
            "finite numeric range and is not verified. Re-run preflight after "
            "editing or resizing due to SVG viewport rounding)."
        )
    estimated_width_mm = math.ceil(scaled_width) / 10.0
    guidance = (
        f"Increase --width-mm to at least ~{estimated_width_mm:.1f} mm, or "
        f"enlarge the source font on {witness_desc} (or make the drawing more "
        "compact horizontally so it scales down less). The estimated width is "
        "not verified. Re-run preflight after resizing due to SVG viewport "
        "rounding."
    )
    if max_height_mm is not None:
        projected_height = height_mm * (estimated_width_mm / width_mm)
        if not math.isfinite(projected_height):
            guidance += (
                f" Note: widening to {estimated_width_mm:.1f} mm would exceed "
                f"--max-height-mm {max_height_mm:g} (projected height exceeds "
                "finite numeric range), so enlarging source text or splitting "
                "the figure is preferable."
            )
        elif projected_height > max_height_mm:
            guidance += (
                f" Note: widening to {estimated_width_mm:.1f} mm would reach "
                f"~{projected_height:.1f} mm tall (over --max-height-mm "
                f"{max_height_mm:g}), so enlarging source text or splitting "
                "the figure is preferable."
            )
    return estimated_width_mm, guidance


def _height_guidance(
    *,
    width_mm: float,
    height_mm: float,
    min_font_pt: float,
    max_height_mm: float,
    minimum_font_pt: float | None,
) -> str:
    scaled_max_width = width_mm * (max_height_mm / height_mm) * 10.0 + 1e-12
    max_width = (
        math.floor(scaled_max_width) / 10.0 if math.isfinite(scaled_max_width) else None
    )
    base = (
        "Reduce vertical span in the source document (tighten vertical "
        "spacing, arrange components horizontally, or split into separate "
        "figures)"
    )
    if max_width is None or max_width <= 0.0:
        return f"{base}."
    if minimum_font_pt is not None:
        projected_font = minimum_font_pt * (max_width / width_mm)
        if projected_font < min_font_pt:
            return (
                f"{base}. Narrowing --width-mm to ~{max_width:.1f} mm is "
                f"estimated to drop the smallest glyph to ~{projected_font:.4f} pt "
                f"(below {min_font_pt:g} pt). Recheck after resizing."
            )
    return (
        f"{base}, or lower --width-mm to at most ~{max_width:.1f} mm "
        "(estimate, recheck after resizing)."
    )


def _run_cli(
    operation: str,
    document: Path,
    *args: object,
    allowed_codes: tuple[int, ...] = (0,),
) -> tuple[int, dict[str, object]]:
    argv = [sys.executable, "-m", "chemvas", operation, str(document), *map(str, args)]
    result = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=COMMAND_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode not in allowed_codes:
        detail = (result.stderr or result.stdout).strip() or "no error output"
        raise RuntimeError(f"{operation} failed ({result.returncode}): {detail}")
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise ValueError(f"{operation} returned non-object JSON")
    return result.returncode, payload


def _verify_source_unchanged(source: Path, expected_sha256: str) -> None:
    if _sha256(source) != expected_sha256:
        raise ValueError(f"Input file changed during preflight: {source}")


def _parse_layout_report(
    report: dict[str, object],
    returncode: int,
    source_sha256: str,
) -> tuple[bool, int, list[dict[str, object]]]:
    if report.get("format") != "chemvas-layout-check-report":
        raise ValueError("Unexpected check-layout report format")
    if report.get("source_sha256") != source_sha256:
        raise ValueError("check-layout source_sha256 does not match input file")
    ok = report.get("ok")
    if not isinstance(ok, bool) or ok is not (returncode == 0):
        raise ValueError("check-layout ok status disagrees with exit status")
    warnings = report.get("warnings")
    warning_count = report.get("warning_count")
    if (
        not isinstance(warnings, list)
        or isinstance(warning_count, bool)
        or not isinstance(warning_count, int)
        or warning_count != len(warnings)
        or (ok and warning_count != 0)
        or (not ok and warning_count == 0)
    ):
        raise ValueError("Inconsistent check-layout warning list or count")

    issues: list[dict[str, object]] = []
    for warning in warnings:
        if not isinstance(warning, dict):
            raise ValueError("Invalid check-layout warning entry")
        code = warning.get("code")
        if not isinstance(code, str) or not code:
            raise ValueError("check-layout warning is missing a valid code")
        message = warning.get("message")
        issue: dict[str, object] = {
            "code": code,
            "message": message if isinstance(message, str) else code,
        }
        if "items" in warning:
            issue["items"] = warning["items"]
        if "bounds" in warning:
            issue["bounds"] = warning["bounds"]
        issue["guidance"] = _layout_guidance(
            code,
            warning.get("items"),
            warning.get("bounds"),
        )
        issues.append(issue)
    return ok, warning_count, issues


def _parse_readability(
    render: dict[str, object],
) -> tuple[str, float | None, dict[str, object] | None, str]:
    readability = render.get("font_readability")
    if not isinstance(readability, dict):
        raise ValueError("render-document report is missing font_readability")
    required = _require_positive_finite(
        readability.get("minimum_required_pt"),
        "font_readability.minimum_required_pt",
    )
    if not math.isclose(required, PROBE_MIN_FONT_PT, rel_tol=1e-6):
        raise ValueError(
            "font_readability.minimum_required_pt does not match measurement probe"
        )
    status = readability.get("status")
    if status == "no-visible-text":
        if (
            readability.get("minimum_font_pt") is not None
            or readability.get("minimum_witness") is not None
        ):
            raise ValueError("Inconsistent no-visible-text readability report")
        return "no-visible-text", None, None, NO_VISIBLE_TEXT_NOTE
    if status == "passed":
        minimum_font_pt = _require_positive_finite(
            readability.get("minimum_font_pt"),
            "font_readability.minimum_font_pt",
        )
        witness = readability.get("minimum_witness")
        if not isinstance(witness, dict):
            raise ValueError("render-document report is missing minimum_witness")
        return "passed", minimum_font_pt, witness, MEASURED_TEXT_NOTE
    raise ValueError(f"Unreadable or unsupported font_readability status: {status!r}")


def _parse_svg_mm(value: object, label: str) -> float:
    if not isinstance(value, str):
        raise ValueError(f"Rendered SVG {label} attribute is missing")
    match = _SVG_MM_RE.fullmatch(value.strip())
    if match is None:
        raise ValueError(
            f"Rendered SVG {label} must be a positive finite mm value, got {value!r}"
        )
    return _require_positive_finite(float(match.group(1)), f"SVG {label}")


def _read_svg_dimensions_mm(svg_path: Path) -> tuple[float, float]:
    dimensions: tuple[float, float] | None = None
    try:
        with svg_path.open("rb") as stream:
            for event, elem in ET.iterparse(stream, events=("start", "end")):
                if event == "start":
                    if dimensions is None:
                        if elem.tag not in {"svg", "{http://www.w3.org/2000/svg}svg"}:
                            raise ValueError(
                                f"Rendered SVG root element must be <svg>, got {elem.tag!r}"
                            )
                        dimensions = (
                            _parse_svg_mm(elem.attrib.get("width"), "width"),
                            _parse_svg_mm(elem.attrib.get("height"), "height"),
                        )
                else:
                    elem.clear()
    except (ET.ParseError, LookupError, UnicodeError) as exc:
        raise ValueError(f"Rendered SVG is not valid XML: {exc}") from exc
    if dimensions is None:
        raise ValueError(f"Rendered SVG has no root element: {svg_path.name}")
    return dimensions


def _parse_render_report(
    report: dict[str, object],
    source_sha256: str,
    svg_path: Path,
) -> tuple[str, float, float, str, float | None, dict[str, object] | None, str]:
    if report.get("format") != "chemvas-document-render-report":
        raise ValueError("Unexpected render-document report format")
    if report.get("source_sha256") != source_sha256:
        raise ValueError("render-document source_sha256 does not match input file")
    if report.get("written") is not True or report.get("output_format") != "svg":
        raise ValueError("render-document did not report a written SVG output")
    if not svg_path.is_file():
        raise ValueError(f"Rendered SVG is missing: {svg_path.name}")
    svg_size = svg_path.stat().st_size
    if svg_size <= 0:
        raise ValueError(f"Rendered SVG is empty: {svg_path.name}")
    output_sha256 = report.get("output_sha256")
    if not isinstance(output_sha256, str) or not _SHA256_RE.fullmatch(output_sha256):
        raise ValueError("Invalid render-document output_sha256")
    if _sha256(svg_path) != output_sha256:
        raise ValueError("Rendered SVG digest does not match render-document report")
    output_bytes = report.get("output_bytes")
    if output_bytes is not None and (
        isinstance(output_bytes, bool) or output_bytes != svg_size
    ):
        raise ValueError("Rendered SVG byte count does not match report")

    _require_positive_finite(report.get("width_points"), "width_points")
    _require_positive_finite(report.get("height_points"), "height_points")
    svg_width_mm, svg_height_mm = _read_svg_dimensions_mm(svg_path)
    readability_status, minimum_font_pt, minimum_witness, readability_note = (
        _parse_readability(report)
    )
    return (
        output_sha256,
        svg_width_mm,
        svg_height_mm,
        readability_status,
        minimum_font_pt,
        minimum_witness,
        readability_note,
    )


def _error_figure(
    source: Path,
    source_sha256: str | None,
    message: str,
    *,
    layout_ok: bool | None = None,
    layout_warning_count: int | None = None,
    prior_issues: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    issues = list(prior_issues or [])
    issues.append(
        {
            "code": "preflight-error",
            "message": message,
            "guidance": (
                "Inspect the source file and error details. Fix unreadable or "
                "invalid content before certifying this figure."
            ),
        }
    )
    return {
        "source": str(source),
        "source_sha256": source_sha256,
        "status": "error",
        "message": message,
        "issues": issues,
        "svg": None,
        "svg_sha256": None,
        "width_mm": None,
        "height_mm": None,
        "minimum_font_pt": None,
        "minimum_witness": None,
        "font_readability_status": None,
        "font_readability_note": None,
        "layout_ok": layout_ok,
        "layout_warning_count": layout_warning_count,
    }


def _inspect_figure(
    source: Path,
    directory: Path,
    svg_name: str,
    *,
    width_mm: float,
    min_font_pt: float,
    max_height_mm: float | None,
) -> dict[str, object]:
    source_abs = source.absolute()
    svg_path = directory / svg_name
    source_sha256: str | None = None
    layout_ok: bool | None = None
    layout_warning_count: int | None = None
    issues: list[dict[str, object]] = []
    try:
        if not source_abs.is_file():
            raise OSError(f"Input file does not exist or is not a file: {source}")
        source_sha256 = _sha256(source_abs)

        layout_code, layout_report = _run_cli(
            "check-layout",
            source_abs,
            allowed_codes=(0, 1),
        )
        _verify_source_unchanged(source_abs, source_sha256)
        layout_ok, layout_warning_count, issues = _parse_layout_report(
            layout_report, layout_code, source_sha256
        )

        _, render_report = _run_cli(
            "render-document",
            source_abs,
            "--width-mm",
            width_mm,
            "--min-font-pt",
            "1e-9",
            "--output",
            svg_path,
        )
        _verify_source_unchanged(source_abs, source_sha256)
        (
            svg_sha256,
            rendered_width_mm,
            height_mm,
            readability_status,
            minimum_font_pt,
            minimum_witness,
            readability_note,
        ) = _parse_render_report(render_report, source_sha256, svg_path)

        if (
            minimum_font_pt is not None
            and minimum_witness is not None
            and minimum_font_pt < min_font_pt
        ):
            readability_status = "below-minimum"
            estimated_width_mm, font_guidance = _font_guidance(
                width_mm=rendered_width_mm,
                height_mm=height_mm,
                min_font_pt=min_font_pt,
                max_height_mm=max_height_mm,
                minimum_font_pt=minimum_font_pt,
                minimum_witness=minimum_witness,
            )
            issues.append(
                {
                    "code": "font-too-small",
                    "message": (
                        f"Smallest visible glyph is {minimum_font_pt:.4f} pt, "
                        f"below the {min_font_pt:g} pt floor."
                    ),
                    "minimum_font_pt": minimum_font_pt,
                    "min_font_pt": min_font_pt,
                    "minimum_witness": minimum_witness,
                    "estimated_width_mm": estimated_width_mm,
                    "guidance": font_guidance,
                }
            )

        if max_height_mm is not None and height_mm > max_height_mm:
            issues.append(
                {
                    "code": "too-tall",
                    "message": (
                        f"Rendered height {height_mm:.2f} mm at "
                        f"{rendered_width_mm:g} mm width exceeds "
                        f"--max-height-mm {max_height_mm:g}."
                    ),
                    "height_mm": height_mm,
                    "max_height_mm": max_height_mm,
                    "guidance": _height_guidance(
                        width_mm=rendered_width_mm,
                        height_mm=height_mm,
                        min_font_pt=min_font_pt,
                        max_height_mm=max_height_mm,
                        minimum_font_pt=minimum_font_pt,
                    ),
                }
            )
    except (
        OSError,
        RuntimeError,
        ValueError,
        OverflowError,
        LookupError,
        UnicodeError,
        ET.ParseError,
        subprocess.TimeoutExpired,
    ) as exc:
        return _error_figure(
            source,
            source_sha256,
            str(exc),
            layout_ok=layout_ok,
            layout_warning_count=layout_warning_count,
            prior_issues=issues,
        )

    return {
        "source": str(source),
        "source_sha256": source_sha256,
        "status": "review" if issues else "pass",
        "issues": issues,
        "svg": svg_name,
        "svg_sha256": svg_sha256,
        "width_mm": rendered_width_mm,
        "height_mm": height_mm,
        "minimum_font_pt": minimum_font_pt,
        "minimum_witness": minimum_witness,
        "font_readability_status": readability_status,
        "font_readability_note": readability_note,
        "layout_ok": layout_ok,
        "layout_warning_count": layout_warning_count,
    }


def preflight(
    sources: Sequence[Path],
    output_dir: Path,
    *,
    width_mm: float = DEFAULT_WIDTH_MM,
    min_font_pt: float = DEFAULT_MIN_FONT_PT,
    max_height_mm: float | None = None,
) -> dict[str, object]:
    if not sources:
        raise ValueError("At least one input .cdxml file is required")
    width_mm = _require_positive_finite(width_mm, "width_mm")
    min_font_pt = _require_positive_finite(min_font_pt, "min_font_pt")
    if max_height_mm is not None:
        max_height_mm = _require_positive_finite(max_height_mm, "max_height_mm")

    directory = output_dir.absolute()
    directory.mkdir()

    digits = max(3, len(str(len(sources))))
    counts = {"pass": 0, "review": 0, "error": 0}
    figures: list[dict[str, object]] = []
    for index, source in enumerate(sources, start=1):
        figure = _inspect_figure(
            source,
            directory,
            f"{index:0{digits}d}.svg",
            width_mm=width_mm,
            min_font_pt=min_font_pt,
            max_height_mm=max_height_mm,
        )
        counts[str(figure["status"])] += 1
        figures.append(figure)

    return {
        "settings": {
            "width_mm": width_mm,
            "min_font_pt": min_font_pt,
            "max_height_mm": max_height_mm,
        },
        "counts": counts,
        "limits": list(PREFLIGHT_LIMITS),
        "figures": figures,
    }


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("files", metavar="FILE.cdxml", nargs="+", type=Path)
    parser.add_argument("--output-dir", metavar="NEW", required=True, type=Path)
    parser.add_argument(
        "--width-mm",
        type=_positive_finite_arg,
        default=DEFAULT_WIDTH_MM,
        help="target publication width in mm (default: %(default)g)",
    )
    parser.add_argument(
        "--min-font-pt",
        type=_positive_finite_arg,
        default=DEFAULT_MIN_FONT_PT,
        help="minimum acceptable visible glyph em size in pt (default: %(default)g)",
    )
    parser.add_argument(
        "--max-height-mm",
        type=_positive_finite_arg,
        default=None,
        help="optional maximum height in mm at target width",
    )
    return parser


def _silence_broken_stdout() -> None:
    try:
        stdout_fd = sys.stdout.fileno()
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
    except (AttributeError, OSError, ValueError):
        return
    try:
        if devnull_fd != stdout_fd:
            os.dup2(devnull_fd, stdout_fd)
    except OSError:
        pass
    finally:
        if devnull_fd != stdout_fd:
            os.close(devnull_fd)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _argument_parser()
    args = parser.parse_args(argv)
    try:
        directory = args.output_dir.absolute()
        report = preflight(
            args.files,
            directory,
            width_mm=args.width_mm,
            min_font_pt=args.min_font_pt,
            max_height_mm=args.max_height_mm,
        )
        payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
        with (directory / "report.json").open("x", encoding="utf-8") as stream:
            stream.write(payload)
        try:
            sys.stdout.write(payload)
            sys.stdout.flush()
        except BrokenPipeError:
            _silence_broken_stdout()
            raise
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"publication_preflight: {exc}\n")

    counts = report["counts"]
    if isinstance(counts, dict):
        if counts.get("error"):
            return 2
        if counts.get("review"):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

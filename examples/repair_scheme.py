"""Standardize reaction schemes in a new directory.

Run python examples/repair_scheme.py SOURCE.cdxml --output-dir NEW.
A trusted --proposer executable reads one JSON request and writes one
{source_sha256, gap} object per round. With --layout PLAN, explicit rows
are fixed and proposals may also specify row_gap. Exit 0 pass, 1 review, or 2 error.
"""

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

from preview_patch import sha256
from publication_preflight import DEFAULT_MIN_FONT_PT, DEFAULT_WIDTH_MM
from repair_figure import (
    assess,
    check_files,
    checked,
    command,
    counts,
    positive,
    promote,
    structure_issues,
)
from scheme_guard import verify_scheme

from chemvas.features.cdxml_document import parse_cdxml_document

_HEX64 = re.compile(r"[0-9a-f]{64}")
DEFAULT_GAP = 12.0
DEFAULT_MIN_GAP = 4.0
DEFAULT_MAX_GAP = 24.0
HORIZONTAL_TOL = 1e-4
NEGLIGIBLE_MOVE = 1e-3
GAP_TOL = 1e-9
UNSUPPORTED_KEYS = (
    "notes",
    "ts_brackets",
    "shapes",
    "orbitals",
    "calculation_plan",
    "perspective",
)


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _point(value):
    return isinstance(value, list) and len(value) == 2 and all(map(_finite, value))


def _int_list(value):
    return (
        isinstance(value, list) and bool(value) and all(type(i) is int for i in value)
    )


def _already_tried(gap, tried):
    return any(math.isclose(gap, prev, rel_tol=0.0, abs_tol=GAP_TOL) for prev in tried)


def _check_groups(groups, sets):
    if groups is None or groups == []:
        return None
    if not isinstance(groups, list) or len(groups) != len(sets):
        return "Unsupported or ambiguous groups"
    seen = set()
    for group in groups:
        if (
            not isinstance(group, dict)
            or group.keys() != {"atoms", "items"}
            or group["items"] != []
            or not _int_list(group["atoms"])
        ):
            return "Unsupported or ambiguous groups"
        key = frozenset(group["atoms"])
        if len(key) != len(group["atoms"]) or key not in sets or key in seen:
            return "Unsupported or ambiguous groups"
        seen.add(key)
    return None


def _check_components(state, components):
    if not isinstance(components, list) or len(components) != 2:
        return None, "Expected exactly two molecular components"
    atoms, parsed, seen = state["model"]["atoms"], [], set()
    for comp in components:
        ids = comp.get("atom_ids") if isinstance(comp, dict) else None
        if not _int_list(ids):
            return None, "Invalid component atom_ids"
        id_set = set(ids)
        if (
            len(id_set) != len(ids)
            or id_set & seen
            or any(str(i) not in atoms for i in ids)
        ):
            return None, "Duplicate, overlapping, or missing component atoms"
        pts = [(atoms[str(i)].get("x"), atoms[str(i)].get("y")) for i in ids]
        if any(not (_finite(x) and _finite(y)) for x, y in pts):
            return None, "Invalid atom coordinates"
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        seen.update(id_set)
        parsed.append(
            {
                "atoms": ids,
                "atom_set": id_set,
                "min_x": min(xs),
                "max_x": max(xs),
                "center_x": (min(xs) + max(xs)) / 2,
                "center_y": (min(ys) + max(ys)) / 2,
            }
        )
    if seen != {int(k) for k in atoms}:
        return None, "Components do not cover all saved atoms"
    sets = [c["atom_set"] for c in parsed]
    group_error = _check_groups(state.get("groups"), sets)
    if group_error:
        return None, group_error
    for ring in state.get("ring_fills") or ():
        rids = ring.get("atom_ids") if isinstance(ring, dict) else None
        if not _int_list(rids) or not any(set(rids) <= s for s in sets):
            return None, "Ring fill does not belong to a single component"
    for mark in state.get("marks") or ():
        atom_id = mark.get("atom_id") if isinstance(mark, dict) else None
        if type(atom_id) is not int or not any(atom_id in s for s in sets):
            return None, "Unattached mark is not supported"
    return parsed, None


def _check_scheme(state, components, has_snapshot):
    if not has_snapshot:
        return None, "Document lacks a Chemvas snapshot"
    for key in UNSUPPORTED_KEYS:
        if state.get(key):
            return None, f"Unsupported document element: {key}"
    arrows = state.get("arrows")
    if not isinstance(arrows, list) or len(arrows) != 1:
        return None, "Expected exactly one reaction arrow"
    arrow = arrows[0]
    if (
        not isinstance(arrow, dict)
        or arrow.get("kind", "arrow") != "arrow"
        or arrow.get("control") is not None
        or bool(arrow.get("double"))
    ):
        return None, "Expected a single straight reaction arrow"
    start, end = arrow.get("start"), arrow.get("end")
    if not (_point(start) and _point(end)):
        return None, "Invalid arrow coordinates"
    dx, dy = end[0] - start[0], end[1] - start[1]
    if dx <= 0:
        return None, "Reaction arrow must point rightward"
    if abs(dy) > HORIZONTAL_TOL:
        return None, "Reaction arrow must be horizontal"
    parsed, reason = _check_components(state, components)
    if reason:
        return None, reason
    left, right = sorted(parsed, key=lambda c: c["center_x"])
    arrow_cx, arrow_y = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
    if not (left["center_x"] < arrow_cx < right["center_x"]):
        return None, "Molecule centers must lie on opposite sides of the arrow"
    labels = arrow.get("labels") if isinstance(arrow.get("labels"), dict) else {}
    return {
        "left_atoms": left["atoms"],
        "right_atoms": right["atoms"],
        "arrow_index": 0,
        "arrow_start": start,
        "arrow_end": end,
        "arrow_length": dx,
        "arrow_labels": labels,
        "left_span_x": [left["min_x"], left["max_x"]],
        "right_span_x": [right["min_x"], right["max_x"]],
        "left_center_x": left["center_x"],
        "right_center_x": right["center_x"],
        "left_gap": start[0] - left["max_x"],
        "right_gap": right["min_x"] - end[0],
        "center_offset_y": [left["center_y"] - arrow_y, right["center_y"] - arrow_y],
    }, None


def default_gap(history, args):
    tried = [entry["gap"] for entry in history if entry.get("gap") is not None]
    if not tried:
        return args.gap
    low, high = args.min_gap, args.max_gap
    low_hit = high_hit = False
    for entry in history:
        gap = entry.get("gap")
        if gap is None:
            continue
        codes = {
            issue.get("code")
            for issue in entry.get("rejected_issues") or ()
            if isinstance(issue, dict)
        }
        need_smaller = "font-too-small" in codes
        need_larger = "too-tall" in codes
        if need_smaller and need_larger:
            return None
        if need_smaller:
            high, high_hit = min(high, gap), True
        elif need_larger or "arrow-structure-overlap" in codes:
            low, low_hit = max(low, gap), True
    if high <= low or not (low_hit or high_hit):
        return None
    if low_hit and high_hit:
        gap = (low + high) / 2.0
    else:
        gap = args.min_gap if high_hit else args.max_gap
    if not (args.min_gap <= gap <= args.max_gap) or _already_tried(gap, tried):
        return None
    return gap


def _default_spacing(history, args, rows):
    row_gap = args.row_gap
    if history:
        last = history[-1]
        row_gap = last["row_gap"]
        if (
            len(rows) > 1
            and row_gap - args.min_row_gap > GAP_TOL
            and any(issue["code"] == "too-tall" for issue in last["rejected_issues"])
        ):
            return last["gap"], args.min_row_gap
    # Height constraints from wider row spacing may no longer apply.
    current = [entry for entry in history if entry["row_gap"] == row_gap]
    gap = default_gap(current, args)
    return None if gap is None else (gap, row_gap)


def validate_proposal(proposal, source_sha256, args, tried):
    layout = getattr(args, "layout", None) is not None
    keys = {"source_sha256", "gap"}
    if layout and isinstance(proposal, dict) and "row_gap" in proposal:
        keys.add("row_gap")
    if (
        not isinstance(proposal, dict)
        or proposal.keys() != keys
        or proposal["source_sha256"] != source_sha256
    ):
        raise ValueError("Expected {source_sha256, gap} bound to current source")
    gap = proposal["gap"]
    if not _finite(gap):
        raise ValueError("Proposed gap must be finite")
    gap = float(gap)
    if not (args.min_gap <= gap <= args.max_gap):
        raise ValueError("Proposed gap is outside [min_gap, max_gap]")
    if layout:
        row_gap = proposal.get("row_gap", args.row_gap)
        if not _finite(row_gap) or not args.min_row_gap <= row_gap <= args.row_gap:
            raise ValueError("Expected finite row_gap in [min_row_gap, row_gap]")
        if any(
            abs(gap - g) <= GAP_TOL and abs(row_gap - r) <= GAP_TOL for g, r in tried
        ):
            raise ValueError("Proposed spacing pair was already tried")
        return gap, float(row_gap)
    if _already_tried(gap, tried):
        raise ValueError("Proposed gap was already tried")
    return gap


def _check_placements(placements, scheme):
    if not isinstance(placements, list) or len(placements) != 2:
        raise ValueError("Invalid layout placements")
    expected_blocks = (scheme["left_atoms"], scheme["right_atoms"])
    axes, centers = [], []
    for col, (placement, expected_atoms) in enumerate(
        zip(placements, expected_blocks, strict=True)
    ):
        if (
            not isinstance(placement, dict)
            or type(placement.get("row")) is not int
            or placement["row"] != 0
            or type(placement.get("column")) is not int
            or placement["column"] != col
            or not _int_list(placement.get("atoms"))
            or placement["atoms"] != expected_atoms
            or not all(
                _finite(placement.get(k)) for k in ("dx", "dy", "anchor_y", "center_x")
            )
        ):
            raise ValueError("Invalid layout placements")
        axes.append(placement["anchor_y"])
        centers.append(placement["center_x"])
    if not math.isclose(axes[0], axes[1], rel_tol=0.0, abs_tol=HORIZONTAL_TOL):
        raise ValueError("Placement anchor_y values disagree")
    if not centers[0] < centers[1]:
        raise ValueError("Placement order is inverted")
    return axes[0]


def _atom_xs(atoms, ids):
    xs = [atoms.get(str(i), {}).get("x") for i in ids]
    if not all(_finite(x) for x in xs):
        raise ValueError("Invalid candidate atom coordinates")
    return xs


def _check_arrow_alignment(after_state, axis, scheme):
    arrows = after_state.get("arrows")
    if (
        not isinstance(arrows, list)
        or len(arrows) != 1
        or not isinstance(arrows[0], dict)
    ):
        raise ValueError("Invalid candidate arrows")
    arrow = arrows[0]
    start, end = arrow.get("start"), arrow.get("end")
    if not (_point(start) and _point(end)):
        raise ValueError("Invalid candidate arrow coordinates")
    if end[0] <= start[0] or abs(end[1] - start[1]) > HORIZONTAL_TOL:
        raise ValueError("Candidate arrow is not rightward horizontal")
    if not math.isclose(start[1], axis, rel_tol=0.0, abs_tol=HORIZONTAL_TOL):
        raise ValueError("Candidate arrow start.y does not match placement anchor_y")
    atoms = after_state["model"]["atoms"]
    left_xs = _atom_xs(atoms, scheme["left_atoms"])
    right_xs = _atom_xs(atoms, scheme["right_atoms"])
    if not (max(left_xs) < start[0] < end[0] < min(right_xs)):
        raise ValueError("Candidate component and arrow order is inverted")
    return arrow


def _max_move(placements, before_arrow, after_arrow):
    return max(_block_move(placements), _arrow_move(before_arrow, after_arrow))


def _block_move(placements):
    return max(max(abs(p["dx"]), abs(p["dy"])) for p in placements)


def _arrow_move(before_arrow, after_arrow):
    return max(
        abs(after_arrow[k][i] - before_arrow[k][i])
        for k in ("start", "end")
        for i in (0, 1)
    )


def build_candidate(source, directory, scheme, gap, tracked, entry):
    directory.mkdir()
    tracked[directory] = directory.stat()
    digest = tracked[source]
    spec = {
        "format": "chemvas-scheme-layout",
        "version": 1,
        "source_sha256": digest,
        "gap": gap,
    }
    if "rows" in scheme:
        spec.update(rows=scheme["rows"], row_gap=entry["row_gap"])
    else:
        spec["rows"] = [
            {
                "blocks": [
                    {"atoms": scheme["left_atoms"]},
                    {"atoms": scheme["right_atoms"]},
                ],
                "arrows": [0],
            }
        ]
    layout_file = directory / "layout.json"
    with layout_file.open("x", encoding="utf-8") as stream:
        json.dump(spec, stream, allow_nan=False)
    tracked[layout_file] = layout_hash = sha256(layout_file)
    candidate = directory / "candidate.cdxml"
    check_files(tracked)
    try:
        out = command(
            [
                sys.executable,
                "-m",
                "chemvas",
                "layout-document",
                str(source),
                "--layout",
                str(layout_file),
                "--output",
                str(candidate),
            ]
        )
    except (ValueError, subprocess.SubprocessError) as exc:
        check_files(tracked)
        entry.update(status="rejected", reason=f"Layout failed: {exc}")
        return None, None, None
    check_files(tracked)
    if (
        not isinstance(out, dict)
        or out.get("format") != "chemvas-scheme-layout-report"
        or out.get("version") != 1
        or out.get("source_sha256") != digest
        or out.get("layout_sha256") != layout_hash
        or out.get("written") is not True
        or out.get("row_count") != len(spec["rows"])
        or out.get("block_count") != sum(len(row["blocks"]) for row in spec["rows"])
    ):
        raise ValueError("Invalid layout-document report")
    out_hash = out.get("output_sha256")
    if (
        not isinstance(out_hash, str)
        or not _HEX64.fullmatch(out_hash)
        or candidate.is_symlink()
        or not candidate.is_file()
        or sha256(candidate) != out_hash
    ):
        raise ValueError("Invalid or mismatched candidate document hash")
    placements = out.get("placements")
    if "rows" in scheme:
        from scheme_rows import placement_axes, retain_source_pngs

        axis = placement_axes(placements, scheme["rows"])
    else:
        axis = _check_placements(placements, scheme)
    tracked[candidate] = out_hash
    w, h = out.get("layout_width"), out.get("layout_height")
    entry.update(
        candidate_sha256=out_hash,
        layout_width=w if _finite(w) else None,
        layout_height=h if _finite(h) else None,
    )
    if "rows" in scheme:
        with checked(tracked):
            data = retain_source_pngs(source, candidate)
            if data is not None:
                candidate = directory / "translated.cdxml"
                with candidate.open("xb") as stream:
                    stream.write(data)
                tracked[candidate] = hashlib.sha256(data).hexdigest()
                entry.update(
                    cli_candidate_sha256=out_hash,
                    candidate_sha256=tracked[candidate],
                    source_pngs_retained=True,
                )
    return candidate, placements, axis


def _propose(
    args, number, inspection, initial, history, report, scheme, digest, expected, tried
):
    if not args.proposer:
        if "rows" in scheme:
            return _default_spacing(history, args, scheme["rows"]), None
        return default_gap(history, args), None
    request = {
        "round": number,
        "inspection": inspection,
        "figure": initial,
        "history": history,
        "settings": report["settings"],
        "source_sha256": digest,
        "scheme": scheme,
    }
    if "rows" in scheme:
        request["arrow_labels"] = report["arrow_labels"]
    check_files(expected)
    try:
        proposal = command([args.proposer], request)
        check_files(expected)
        return validate_proposal(proposal, digest, args, tried), None
    except (ValueError, OverflowError, subprocess.SubprocessError) as exc:
        check_files(expected)
        return None, f"Invalid proposal: {exc}"


def _verify_candidate(source, candidate, placements, axis, scheme, report, tracked):
    with checked(tracked):
        invariant = verify_scheme(source, candidate, placements)
        after_state = parse_cdxml_document(candidate.read_bytes()).state
    if not isinstance(invariant, str) or not _HEX64.fullmatch(invariant):
        raise ValueError("Invalid structure digest")
    if report.setdefault("invariant_sha256", invariant) != invariant:
        raise ValueError("Structure digest changed")
    if "rows" in scheme:
        from scheme_rows import verify_rows

        verify_rows(after_state, axis, scheme["rows"])
        return after_state["arrows"]
    return _check_arrow_alignment(after_state, axis, scheme)


def _rejection_reason(before_counts, after_counts):
    if after_counts - before_counts:
        return "Candidate introduced new issues"
    if after_counts < before_counts:
        return "Candidate reduced issues but did not pass all checks"
    return "Candidate did not resolve issues"


def repair(args, report, expected, preflight_settings):
    source, digest, history = args.source, expected[args.source], report["history"]
    initial = assess(source, args.output_dir / "initial", preflight_settings, expected)
    report["initial"] = report["final"] = initial
    if initial["status"] == "error":
        raise ValueError(initial.get("message", "Initial preflight failed"))
    if fixed := structure_issues(initial):
        report["unsupported_reason"] = "Spacing cannot change: " + ", ".join(fixed)
        return source, "unsupported", "review"
    with checked(expected):
        inspection = command(
            [sys.executable, "-m", "chemvas", "inspect-document", str(source)]
        )
        doc = parse_cdxml_document(source.read_bytes())
    if (
        not isinstance(inspection, dict)
        or inspection.get("source_sha256") != digest
        or doc.source_sha256 != digest
    ):
        raise ValueError("Invalid inspection or source hash")
    components = inspection.get("components")
    if getattr(args, "layout", None) is not None:
        from scheme_rows import read_rows

        with checked(expected):
            rows = read_rows(
                args.layout, digest, doc.state, components, doc.has_snapshot
            )
        scheme = {"rows": rows}
        report["arrow_labels"] = [a.get("labels") or {} for a in doc.state["arrows"]]
    else:
        scheme, unsupported = _check_scheme(doc.state, components, doc.has_snapshot)
        if unsupported:
            report["unsupported_reason"] = unsupported
            return source, "unsupported", "review"
    report["scheme"] = scheme
    before_arrows = doc.state["arrows"]
    before_counts = counts(initial)
    tried = []

    while len(history) < args.max_rounds:
        number = len(history) + 1
        entry = {
            "round": number,
            "source_sha256": digest,
            "gap": None,
            "status": "rejected",
            "rejected_issues": [],
        }
        spacing, error = _propose(
            args,
            number,
            inspection,
            initial,
            history,
            report,
            scheme,
            digest,
            expected,
            tried,
        )
        if error:
            entry["reason"] = error
            history.append(entry)
            continue
        if spacing is None:
            break
        tried.append(spacing)
        if "rows" in scheme:
            gap, entry["row_gap"] = spacing
        else:
            gap = spacing
        entry.update(gap=gap, status="error")
        history.append(entry)

        tracked = expected.copy()
        directory = args.output_dir / f"round-{number:03d}"
        candidate, placements, axis = build_candidate(
            source, directory, scheme, gap, tracked, entry
        )
        if candidate is None:
            continue
        verified_arrows = _verify_candidate(
            source, candidate, placements, axis, scheme, report, tracked
        )
        if "rows" in scheme:
            moves = [
                _arrow_move(old, new)
                for old, new in zip(before_arrows, verified_arrows, strict=True)
            ]
            entry["arrow_displacements"] = moves
            move = max(max(moves), _block_move(placements))
        else:
            move = _max_move(placements, before_arrows[0], verified_arrows)
        entry["max_displacement"] = move
        after = assess(candidate, directory / "preflight", preflight_settings, tracked)
        entry.update(
            minimum_font_pt=after.get("minimum_font_pt"),
            height_mm=after.get("height_mm"),
            rejected_issues=after["issues"],
        )
        if after["status"] == "error":
            entry["status"] = "error"
            raise ValueError(after.get("message", "Candidate preflight failed"))
        if after["status"] == "pass":
            if initial["status"] == "pass" and move <= NEGLIGIBLE_MOVE:
                entry.update(
                    status="unchanged",
                    reason="Already aligned within tolerance",
                    rejected_issues=[],
                )
                return source, "already_aligned", "pass"
            if tracked[candidate] == digest:
                entry.update(status="rejected", reason="Candidate did not change input")
                continue
            entry.update(
                status="accepted",
                reason="Passed preflight and scheme verification",
                remaining_issues=[],
                rejected_issues=[],
            )
            expected.update(tracked)
            report["final"] = after
            return candidate, "pass", "pass"
        entry.update(
            status="rejected",
            reason=_rejection_reason(before_counts, counts(after)),
        )
    return source, "exhausted", "review"


def run(args, report, stream, preflight_settings):
    source = args.source
    if source.is_symlink() or not source.is_file():
        raise ValueError("Expected a regular source file")
    report["source_sha256"] = sha256(source)
    expected = {
        args.output_dir: args.output_dir.stat(),
        args.output_dir / "report.json": os.fstat(stream.fileno()),
        source: report["source_sha256"],
    }
    if getattr(args, "layout", None) is not None:
        if args.layout.is_symlink() or not args.layout.is_file():
            raise ValueError("Expected a regular layout file")
        expected[args.layout] = report["layout_sha256"] = sha256(args.layout)
    with checked(expected):
        current, reason, status = repair(args, report, expected, preflight_settings)
    verified = reason != "unsupported" and bool(report.get("invariant_sha256"))
    if status == "pass" and not verified:
        raise ValueError("Cannot pass without scheme verification")
    if (
        status == "pass"
        and current != source
        and expected[current] != report["source_sha256"]
        and report["final"]["status"] == "pass"
    ):
        promote(current, args.output_dir, expected)
        report.update(revised="revised.cdxml", revised_sha256=expected[current])
    report.update(status=status, structure_verified=verified, stop_reason=reason)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name, opts in (
        ("source", {"type": Path}),
        ("--output-dir", {"required": True, "type": Path}),
        ("--layout", {"type": Path, "metavar": "PLAN"}),
        ("--row-gap", {"type": positive, "default": 30.0}),
        ("--min-row-gap", {"type": positive, "default": 6.0}),
        ("--proposer", {}),
        ("--max-rounds", {"type": int, "default": 4}),
        ("--width-mm", {"type": positive, "default": DEFAULT_WIDTH_MM}),
        ("--min-font-pt", {"type": positive, "default": DEFAULT_MIN_FONT_PT}),
        ("--max-height-mm", {"type": positive}),
        ("--gap", {"type": positive, "default": DEFAULT_GAP}),
        ("--min-gap", {"type": positive, "default": DEFAULT_MIN_GAP}),
        (
            "--max-gap",
            {
                "type": positive,
                "default": None,
                "help": "maximum gap (default: 24, or --gap if larger)",
            },
        ),
    ):
        p.add_argument(name, **opts)
    args = p.parse_args()
    if args.proposer is not None and not args.proposer.strip():
        p.error("--proposer requires an executable")
    if args.max_rounds < 1:
        p.error("--max-rounds must be positive")
    if args.min_gap > args.gap:
        p.error("--min-gap must not exceed --gap")
    if args.layout is not None:
        args.layout = args.layout.absolute()
        if args.min_row_gap > args.row_gap:
            p.error("--min-row-gap must not exceed --row-gap")
    if args.max_gap is None:
        args.max_gap = max(DEFAULT_MAX_GAP, args.gap)
    elif args.max_gap < args.gap:
        p.error("--max-gap must be at least --gap")
    args.source, args.output_dir = args.source.absolute(), args.output_dir.absolute()
    preflight_settings = {
        "width_mm": args.width_mm,
        "min_font_pt": args.min_font_pt,
        "max_height_mm": args.max_height_mm,
    }
    settings = {
        **preflight_settings,
        "gap": args.gap,
        "min_gap": args.min_gap,
        "max_gap": args.max_gap,
        "max_rounds": args.max_rounds,
    }
    if args.layout is not None:
        settings.update(row_gap=args.row_gap, min_row_gap=args.min_row_gap)
    report = {
        "status": "error",
        "structure_verified": False,
        "history": [],
        "initial": None,
        "final": None,
        "settings": settings,
        "source": str(args.source),
        "revised": None,
    }
    try:
        if args.output_dir.parent.is_symlink():
            raise OSError("Output parent must not be a symlink")
        args.output_dir.mkdir()
        with (args.output_dir / "report.json").open("x", encoding="utf-8") as stream:
            try:
                run(args, report, stream, preflight_settings)
            except Exception as exc:
                report.update(error=str(exc), stop_reason="error")
                if report["history"] and report["history"][-1]["status"] == "error":
                    report["history"][-1]["reason"] = str(exc)
            payload = json.dumps(report, indent=2, allow_nan=False)
            print(payload, file=stream)
    except OSError as exc:
        p.exit(2, f"repair_scheme: {exc}\n")
    print(payload)
    return {"pass": 0, "review": 1, "error": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())

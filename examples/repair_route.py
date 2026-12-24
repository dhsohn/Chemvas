"""Lay out a CDXML route using a fixed plan and fixed publication limits.

Run python examples/repair_route.py SOURCE.cdxml --layout route.json --output-dir NEW.
A trusted --proposer executable reads one JSON request per round and returns
only {source_sha256, gap, row_gap}. Exit 0 for pass, 1 for review, 2 for error.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from preview_patch import sha256
from repair_figure import (
    assess,
    checked,
    command,
    positive,
    promote,
    structure_issues,
)
from repair_scheme import NEGLIGIBLE_MOVE, _arrow_move, _block_move
from route_geometry import arrange_route
from route_guard import verify_route
from route_plan import read_route
from route_publication import publication
from route_vector import IntersectionError, vector
from scheme_rows import retain_source_pngs

from chemvas.bootstrap.document_cli_shared import (
    MAX_DOCUMENT_BYTES,
    MAX_GRAPHICS_RECORDS,
    encode_cli_document,
    graphics_record_count,
)
from chemvas.domain.document import build_normalized_document_payload
from chemvas.features.cdxml_document import read_cdxml_document
from chemvas.features.document_files import read_exact_document

MIN_GAP, MAX_GAP = 4.0, 100.0


def default_spacing(args, history):
    if not history:
        return args.gap, args.row_gap
    last = history[-1]
    gap, row_gap = last["gap"], last["row_gap"]
    codes = {issue["code"] for issue in last["rejected_issues"]}
    overlap = any(code.endswith("-overlap") for code in codes)
    if "too-tall" in codes:
        row_gap = max(MIN_GAP, row_gap / 2)
    elif overlap:
        row_gap = min(MAX_GAP, row_gap * 1.5)
    if "font-too-small" in codes:
        gap = max(MIN_GAP, gap / 2)
    elif overlap:
        gap = min(MAX_GAP, gap * 1.5)
    return gap, row_gap


def propose(executable, request, tried):
    proposal = command([executable], request)
    if (
        not isinstance(proposal, dict)
        or proposal.keys() != {"source_sha256", "gap", "row_gap"}
        or proposal["source_sha256"] != request["source_sha256"]
    ):
        raise ValueError("Expected {source_sha256, gap, row_gap} for this source")
    pair = proposal["gap"], proposal["row_gap"]
    if not all(type(v) in (int, float) and MIN_GAP <= v <= MAX_GAP for v in pair):
        raise ValueError("Expected finite spacing values in [4, 100]")
    if pair in tried:
        raise ValueError("Spacing pair already tried")
    return pair


def save(path, data, expected):
    with checked(expected):
        with path.open("xb") as stream:
            stream.write(data)
        expected[path] = hashlib.sha256(data).hexdigest()
    return path


def build_candidate(source, directory, state, version, plan, entry, expected):
    with checked(expected):
        directory.mkdir()
        expected[directory] = directory.stat()
        candidate, placements = arrange_route(
            state, plan, entry["gap"], entry["row_gap"]
        )
    with checked(expected):
        payload = build_normalized_document_payload(candidate, version)
        data = encode_cli_document(payload, max_bytes=MAX_DOCUMENT_BYTES)
    path = save(directory / "candidate.cdxml", data, expected)
    with checked(expected):
        retained = retain_source_pngs(source, path)
    if retained is not None:
        entry.update(cli_candidate_sha256=expected[path], source_pngs_retained=True)
        path = save(directory / "translated.cdxml", retained, expected)
    entry["candidate_sha256"] = expected[path]
    with checked(expected):
        invariant = verify_route(source, path, plan, candidate, placements)
    if not isinstance(invariant, str) or not re.fullmatch("[0-9a-f]{64}", invariant):
        raise ValueError("Invalid structure digest")

    move = _block_move(placements)
    for old, new in zip(state["arrows"], candidate["arrows"], strict=True):
        move = max(move, _arrow_move(old, new))
    notes = zip(state.get("notes", []), candidate.get("notes", []), strict=True)
    for old, new in notes:
        move = max(move, abs(old["x"] - new["x"]), abs(old["y"] - new["y"]))
    entry.update(max_displacement=move, structure_verified=True)
    return path, invariant


def repair(args, report, expected, limits):
    source, digest = args.source, expected[args.source]
    with checked(expected):
        doc = read_cdxml_document(source)
        if doc.source_sha256 != digest or not doc.has_snapshot:
            raise ValueError("Expected an intact Chemvas snapshot")
        if graphics_record_count(doc.state) > MAX_GRAPHICS_RECORDS:
            raise ValueError("Document exceeds the layout graphics limit")
    with checked(expected):
        original = read_exact_document(source, max_bytes=MAX_DOCUMENT_BYTES).document
        if original.source_sha256 != digest:
            raise ValueError("Source hash mismatch")
        version = int(original.payload["version"])
    with checked(expected):
        inspection = command(
            [sys.executable, "-m", "chemvas", "inspect-document", str(source)]
        )
        if (
            not isinstance(inspection, dict)
            or inspection.get("source_sha256") != digest
        ):
            raise ValueError("Invalid inspection or source hash")
    with checked(expected):
        plan = read_route(
            args.layout, digest, doc.state, inspection["components"], doc.has_snapshot
        )
    report["scheme"] = plan
    report["arrow_labels"] = [a.get("labels") or {} for a in doc.state["arrows"]]
    initial = assess(source, args.output_dir / "initial", limits, expected)
    report["initial"] = report["final"] = initial
    if initial["status"] == "error":
        raise ValueError(initial.get("message", "Initial preflight failed"))
    if fixed := structure_issues(initial):
        report["unsupported_reason"] = "Spacing cannot change: " + ", ".join(fixed)
        return None, "unsupported"

    history, tried = report["history"], set()
    for number in range(1, args.max_rounds + 1):
        entry = dict(
            round=number,
            source_sha256=digest,
            status="error",
            rejected_issues=[],
            gap=None,
            row_gap=None,
            structure_verified=False,
        )
        if args.proposer:
            request = dict(
                round=number,
                inspection=inspection,
                figure=initial,
                history=history,
                settings=report["settings"],
                source_sha256=digest,
                scheme=plan,
                arrow_labels=report["arrow_labels"],
            )
            with checked(expected):
                try:
                    pair = propose(args.proposer, request, tried)
                except (ValueError, OverflowError, subprocess.SubprocessError) as exc:
                    entry.update(status="rejected", reason=f"Invalid proposal: {exc}")
                    history.append(entry)
                    continue
        else:
            pair = default_spacing(args, history)
            if pair in tried:
                break
        tried.add(pair)
        entry.update(gap=pair[0], row_gap=pair[1])
        history.append(entry)
        directory = args.output_dir / f"round-{number:03d}"
        path, invariant = build_candidate(
            source, directory, doc.state, version, plan, entry, expected
        )
        if report.setdefault("invariant_sha256", invariant) != invariant:
            raise ValueError("Structure digest changed")
        after = assess(path, directory / "preflight", limits, expected)
        entry.update(
            minimum_font_pt=after.get("minimum_font_pt"),
            height_mm=after.get("height_mm"),
            rejected_issues=after["issues"],
        )
        if after["status"] == "error":
            raise ValueError(after.get("message", "Candidate preflight failed"))
        if after["status"] != "pass":
            entry.update(status="rejected", reason="Candidate failed preflight")
            continue
        with checked(expected):
            data = publication(path, plan)
        native = save(directory / "publication.cdxml", data, expected)
        proof = assess(native, directory / "publication", limits, expected)
        entry["publication"] = proof
        if proof["status"] == "error":
            raise ValueError(proof.get("message", "Publication preflight failed"))
        if proof["status"] != "pass":
            entry.update(
                status="rejected",
                reason="Rounded route failed preflight",
                rejected_issues=proof["issues"],
            )
            continue
        with checked(expected):
            try:
                drawing, readability = vector(path, plan, limits)
            except IntersectionError as exc:
                entry.update(
                    status="rejected",
                    reason=str(exc),
                    rejected_issues=[{"code": exc.code}],
                )
                continue
        svg = save(directory / "vector.svg", drawing, expected)
        report["vector"] = dict(svg=str(svg), svg_sha256=expected[svg], **readability)
        report["publication"] = proof
        if expected[path] == digest or entry["max_displacement"] <= NEGLIGIBLE_MOVE:
            if initial["status"] == "pass":
                entry.update(status="unchanged", reason="Already aligned")
                return None, "already_aligned"
            entry.update(status="rejected", reason="No significant change")
            continue
        entry.update(status="accepted", remaining_issues=[])
        report["final"] = after
        return path, "pass"
    return None, "exhausted"


def run(args, report, stream, limits):
    expected = {
        args.output_dir: args.output_dir.stat(),
        args.output_dir / "report.json": os.fstat(stream.fileno()),
    }
    for path, key in ((args.source, "source_sha256"), (args.layout, "layout_sha256")):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular file: {path}")
        expected[path] = report[key] = sha256(path)
    with checked(expected):
        path, reason = repair(args, report, expected, limits)
    if reason in ("pass", "already_aligned"):
        root = args.output_dir
        svg = Path(report["vector"]["svg"])
        with checked(expected):
            data = (svg.parent / "publication.cdxml").read_bytes()
            drawing = svg.read_bytes()
        save(root / "publication.cdxml", data, expected)
        save(root / "publication.svg", drawing, expected)
    if path is not None:
        promote(path, args.output_dir, expected)
        report.update(revised="revised.cdxml", revised_sha256=expected[path])
    report.update(
        status="pass" if reason in ("pass", "already_aligned") else "review",
        stop_reason=reason,
        structure_verified=bool(report.get("invariant_sha256")),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--layout", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--width-mm", type=positive, default=160.0)
    parser.add_argument("--min-font-pt", type=positive, default=6.0)
    parser.add_argument("--max-height-mm", type=positive)
    parser.add_argument("--gap", type=positive, default=16.0)
    parser.add_argument("--row-gap", type=positive, default=24.0)
    parser.add_argument("--max-rounds", type=int, default=4)
    parser.add_argument("--proposer")
    args = parser.parse_args()
    if args.max_rounds < 1:
        parser.error("--max-rounds must be positive")
    if args.proposer is not None and not args.proposer.strip():
        parser.error("--proposer requires an executable")
    if not all(MIN_GAP <= v <= MAX_GAP for v in (args.gap, args.row_gap)):
        parser.error("--gap and --row-gap must be in [4, 100]")
    args.source = args.source.absolute()
    args.layout = args.layout.absolute()
    args.output_dir = args.output_dir.absolute()
    limits = dict(
        width_mm=args.width_mm,
        min_font_pt=args.min_font_pt,
        max_height_mm=args.max_height_mm,
    )
    settings = dict(
        **limits,
        gap=args.gap,
        row_gap=args.row_gap,
        max_rounds=args.max_rounds,
        min_gap=MIN_GAP,
        max_gap=MAX_GAP,
        min_row_gap=MIN_GAP,
        max_row_gap=MAX_GAP,
    )
    report = dict(
        status="error",
        structure_verified=False,
        history=[],
        initial=None,
        final=None,
        settings=settings,
        source=str(args.source),
        revised=None,
    )
    try:
        if args.output_dir.parent.is_symlink():
            raise OSError("Output parent must not be a symlink")
        args.output_dir.mkdir()
        with (args.output_dir / "report.json").open("x", encoding="utf-8") as stream:
            try:
                run(args, report, stream, limits)
            except Exception as exc:
                report.update(error=str(exc), stop_reason="error")
                if report["history"] and report["history"][-1]["status"] == "error":
                    report["history"][-1]["reason"] = str(exc)
            payload = json.dumps(report, indent=2, allow_nan=False)
            print(payload, file=stream)
    except OSError as exc:
        parser.exit(2, f"repair_route: {exc}\n")
    print(payload)
    return {"pass": 0, "review": 1, "error": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())

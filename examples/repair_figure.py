"""Repair note overlaps with fixed publication settings in a new directory.

Run python examples/repair_figure.py SOURCE.cdxml --output-dir NEW.
A trusted --proposer executable reads one JSON request and writes one graph
patch per round. Exit 0 for pass, 1 for review, or 2 for error.
"""

import argparse
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from preview_patch import preview, sha256
from publication_preflight import DEFAULT_MIN_FONT_PT, DEFAULT_WIDTH_MM, preflight
from repair_guard import _moves, verify_moves

# Drawing issues inside one structure. Moving notes or whole components
# cannot change them: they never implicate a note here, and the spacing
# repairs stop for review instead of searching.
STRUCTURE_ISSUE_CODES = frozenset(
    {
        "hidden-carbon",
        "invisible-bond",
        "obscured-bond",
        "overvalent-atom",
        "uneven-bond-length",
        "zero-length-bond",
    }
)


def structure_issues(figure):
    return sorted({i["code"] for i in figure["issues"]} & STRUCTURE_ISSUE_CODES)


def check_files(expected):
    for path, digest in expected.items():
        if isinstance(digest, os.stat_result):
            if path.is_symlink() or not os.path.samestat(path.stat(), digest):
                raise ValueError(f"Changed path: {path}")
        elif path.is_symlink() or not path.is_file() or sha256(path) != digest:
            raise ValueError(f"Changed or unsafe file: {path}")


@contextmanager
def checked(expected):
    check_files(expected)
    try:
        yield
    finally:
        check_files(expected)


def command(argv, request=None):
    result = subprocess.run(
        argv,
        input=json.dumps(request, allow_nan=False) if request else None,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    return json.loads(result.stdout)


def assess(document, directory, settings, expected):
    with checked(expected):
        (figure,) = preflight([document], directory, **settings)["figures"]
    if figure["source_sha256"] != expected[document]:
        raise ValueError("Preflight hash mismatch")
    issues = figure["issues"]
    if not isinstance(issues, list) or figure["status"] not in {
        "error",
        "review" if issues else "pass",
    }:
        raise ValueError("Inconsistent preflight result")
    if figure["svg"]:
        svg = directory / figure["svg"]
        figure["svg"] = str(svg)
        expected[svg] = figure["svg_sha256"]
        check_files(expected)
    return figure


def counts(figure):
    def key(issue):
        items = sorted(
            json.dumps(item, sort_keys=True) for item in issue.get("items", [])
        )
        return issue["code"], tuple(items)

    return Counter(map(key, figure["issues"]))


def implicated(figure):
    return sorted(
        {
            item["index"]
            for issue in figure["issues"]
            if issue["code"].endswith("-overlap") or issue["code"] == "outside-sheet"
            for item in issue.get("items", [])
            if item.get("kind") == "note" and type(item.get("index")) is int
        }
    )


def nearby(request):
    inspection = request["inspection"]
    digest = inspection["source_sha256"]
    tried = [
        entry["operations"]
        for entry in request["history"]
        if entry["source_sha256"] == digest
    ]
    for index in reversed(request["allowed_note_indices"]):
        note = inspection["notes"][index]
        x, y = note["position"] if "x" not in note else (note["x"], note["y"])
        for dx, dy in ((22, 0), (0, 22), (0, -22), (-22, 0)):
            move = dict(op="move_note", note_index=index, x=x + dx, y=y + dy)
            if [move] not in tried:
                return dict(
                    format="chemvas-graph-patch",
                    version=1,
                    source_sha256=digest,
                    operations=[move],
                )
    return None


def validate(patch, request):
    inspection = request["inspection"]
    if (
        not isinstance(patch, dict)
        or patch.keys() != {"format", "version", "source_sha256", "operations"}
        or patch["format"] != "chemvas-graph-patch"
        or type(patch["version"]) is not int
        or patch["version"] != 1
        or patch["source_sha256"] != inspection["source_sha256"]
    ):
        raise ValueError("Expected a graph patch bound to the current source_sha256")
    notes = [
        note if "x" in note else dict(zip(("x", "y"), note["position"], strict=True))
        for note in inspection["notes"]
    ]
    moves = _moves(patch["operations"], notes)
    if not moves.keys() <= set(request["allowed_note_indices"]):
        raise ValueError("Only implicated notes may move")


def candidate_for(current, directory, patch, expected, report):
    directory.mkdir()
    patch_file = directory / "patch.json"
    with patch_file.open("x", encoding="utf-8") as stream:
        json.dump(patch, stream, allow_nan=False)
    expected[directory] = directory.stat()
    expected[patch_file] = sha256(patch_file)
    folder = directory / "preview"
    with checked(expected):
        try:
            result = preview(current, patch_file, folder)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            report["history"][-1].update(
                status="rejected", reason=f"Preview failed: {exc}"
            )
            return None
    expected[folder] = folder.stat()
    candidate = folder / "revised.cdxml"
    digest = result["revised_sha256"]
    if (
        result["source_sha256"] != expected[current]
        or result["layout"]["source_sha256"] != digest
        or result["status"] not in {"clean", "warnings"}
    ):
        raise ValueError("Invalid preview report")
    expected[candidate] = digest
    with checked(expected):
        invariant = verify_moves(current, candidate, patch["operations"])
    if not re.fullmatch("[0-9a-f]{64}", invariant):
        raise ValueError("Invalid structure digest")
    if report.setdefault("invariant_sha256", invariant) != invariant:
        raise ValueError("Structure digest changed")
    return candidate


def promote(current, directory, expected):
    destination = directory / "revised.cdxml"
    check_files(expected)
    data = current.read_bytes()
    stream = destination.open("xb")
    try:
        with stream:
            stream.write(data)
        check_files({**expected, destination: expected[current]})
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def repair(args, report, expected):
    current = args.source
    settings = report["settings"]
    history = report["history"]
    figure = assess(current, args.output_dir / "initial", settings, expected)
    report["initial"] = report["final"] = figure
    if figure["status"] == "error":
        raise ValueError(figure.get("message", "Initial preflight failed"))

    while figure["issues"]:
        allowed = implicated(figure)
        if not allowed:
            return current, "unsupported"
        if len(history) >= args.max_rounds:
            return current, "exhausted"
        with checked(expected):
            inspection = command(
                [sys.executable, "-m", "chemvas", "inspect-document", current]
            )
        digest = expected[current]
        if inspection["source_sha256"] != digest or not isinstance(
            inspection["notes"], list
        ):
            raise ValueError("Invalid inspection or source hash")
        if allowed[0] < 0 or allowed[-1] >= len(inspection["notes"]):
            raise ValueError("Invalid layout note index")
        number = len(history) + 1
        request = dict(
            round=number,
            inspection=inspection,
            figure=figure,
            history=history,
            settings=settings,
            allowed_note_indices=allowed,
        )
        entry = dict(
            round=number,
            source_sha256=digest,
            status="rejected",
            operations=None,
            rejected_issues=[],
        )
        with checked(expected):
            try:
                if args.proposer:
                    patch = command([args.proposer], request)
                else:
                    patch = nearby(request)
                    if patch is None:
                        return current, "exhausted"
                validate(patch, request)
            except (ValueError, OverflowError, subprocess.SubprocessError) as exc:
                entry["reason"] = f"Invalid proposal: {exc}"
                history.append(entry)
                continue

        entry.update(operations=patch["operations"], status="error")
        history.append(entry)
        directory = args.output_dir / f"round-{number:03d}"
        tracked = expected.copy()
        candidate = candidate_for(current, directory, patch, tracked, report)
        if candidate is None:
            continue
        after = assess(candidate, directory / "preflight", settings, tracked)
        entry.update(
            candidate_sha256=tracked[candidate],
            status="rejected",
            rejected_issues=after["issues"],
        )
        before_counts, after_counts = counts(figure), counts(after)
        if after["status"] == "error":
            entry["status"] = "error"
            raise ValueError(after.get("message", "Candidate preflight failed"))
        elif after_counts < before_counts:
            entry.update(
                status="accepted",
                reason="Strictly fewer issues",
                remaining_issues=after["issues"],
                rejected_issues=[],
            )
            current = candidate
            expected.update(tracked)
            report["final"] = figure = after
        elif after_counts - before_counts:
            entry["reason"] = "Candidate introduced new issues"
        else:
            entry["reason"] = "Candidate did not reduce issues"
    return current, "pass"


def run(args, report, stream):
    source = args.source
    if source.is_symlink() or not source.is_file():
        raise ValueError("Expected a regular source file")
    report["source_sha256"] = sha256(source)
    expected = {
        args.output_dir: args.output_dir.stat(),
        args.output_dir / "report.json": os.fstat(stream.fileno()),
        source: report["source_sha256"],
    }
    with checked(expected):
        current, reason = repair(args, report, expected)
    if current != source:
        promote(current, args.output_dir, expected)
        report.update(revised="revised.cdxml", revised_sha256=expected[current])
    report.update(
        status=report["final"]["status"], structure_verified=True, stop_reason=reason
    )


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("Expected a positive finite number")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--proposer")
    parser.add_argument("--max-rounds", type=int, default=4)
    parser.add_argument("--width-mm", type=positive, default=DEFAULT_WIDTH_MM)
    parser.add_argument("--min-font-pt", type=positive, default=DEFAULT_MIN_FONT_PT)
    parser.add_argument("--max-height-mm", type=positive)
    args = parser.parse_args()
    if args.proposer is not None and not args.proposer.strip():
        parser.error("--proposer requires an executable")
    if args.max_rounds < 1:
        parser.error("--max-rounds must be positive")
    args.source = args.source.absolute()
    args.output_dir = args.output_dir.absolute()
    settings = dict(
        width_mm=args.width_mm,
        min_font_pt=args.min_font_pt,
        max_height_mm=args.max_height_mm,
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
                run(args, report, stream)
            except Exception as exc:
                report.update(error=str(exc), stop_reason="error")
                if report["history"] and report["history"][-1]["status"] == "error":
                    report["history"][-1]["reason"] = str(exc)
            payload = json.dumps(report, indent=2, allow_nan=False)
            print(payload, file=stream)
    except OSError as exc:
        parser.exit(2, f"repair_figure: {exc}\n")
    print(payload)
    return {"pass": 0, "review": 1, "error": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())

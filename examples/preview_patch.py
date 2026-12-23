"""Preview a Chemvas patch without overwriting either input.

Usage: python examples/preview_patch.py SOURCE.cdxml PATCH.json --output-dir NEW
Exit 0 for clean layout, 1 for a preview with warnings, or 2 on error.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def preview(source: Path, patch: Path, directory: Path) -> dict:
    source_hash = sha256(source)
    raw = patch.read_bytes()
    request = json.loads(raw)
    if not isinstance(request, dict) or request.get("source_sha256") != source_hash:
        raise ValueError("Missing or stale patch source_sha256")

    directory.mkdir()
    revised = directory / "revised.cdxml"
    expected = {source: source_hash, patch: hashlib.sha256(raw).hexdigest()}

    def verify() -> None:
        for path, digest in expected.items():
            if sha256(path) != digest:
                raise ValueError(f"File changed during preview: {path}")

    def command(operation: str, document: Path, *args: object) -> dict:
        verify()
        argv = [sys.executable, "-m", "chemvas", operation, str(document)]
        result = subprocess.run(
            [*argv, *map(str, args)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        verify()
        code = result.returncode
        if code and not (operation == "check-layout" and code == 1):
            raise RuntimeError(f"{operation} failed ({code}): {result.stderr}")
        report = json.loads(result.stdout)
        if (
            not isinstance(report, dict)
            or report.get("source_sha256") != expected[document]
        ):
            raise ValueError(f"Invalid {operation} report or source_sha256")
        if operation == "check-layout" and report.get("ok") is not (code == 0):
            raise ValueError("Layout report disagrees with exit status")
        return report

    # Patch reports identify the document and candidate, but omit the patch hash.
    with TemporaryDirectory(dir=directory) as temp:
        snapshot = Path(temp) / "patch.json"
        snapshot.write_bytes(raw)
        expected[snapshot] = expected[patch]
        dry = command("apply-patch", source, snapshot, "--dry-run")
        candidate = dry.get("candidate_sha256")
        if not isinstance(candidate, str) or not re.fullmatch(
            "[0-9a-f]{64}", candidate
        ):
            raise ValueError("Invalid dry-run candidate_sha256")
        applied = command("apply-patch", source, snapshot, "--output", revised)
        if applied.get("candidate_sha256") != candidate or sha256(revised) != candidate:
            raise ValueError("Revised document does not match the dry run")
        del expected[snapshot]

    expected[revised] = candidate
    layout = command("check-layout", revised)
    for document, name in ((revised, "after.png"), (source, "before.png")):
        output = directory / name
        render = command(
            "render-document", document, "--output", output, "--width-mm", 84
        )
        if not output.stat().st_size or render.get("output_sha256") != sha256(output):
            raise ValueError(f"Invalid render: {name}")
        expected[output] = render["output_sha256"]

    verify()
    return {
        "status": "clean" if layout["ok"] else "warnings",
        "source_sha256": source_hash,
        "revised_sha256": candidate,
        "layout": layout,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("patch", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        directory = args.output_dir.absolute()
        report = preview(args.source.absolute(), args.patch.absolute(), directory)
        payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
        with (directory / "report.json").open("x", encoding="utf-8") as stream:
            stream.write(payload)
        sys.stdout.write(payload)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"preview_patch: {exc}\n")
    return 0 if report["status"] == "clean" else 1


if __name__ == "__main__":
    sys.exit(main())

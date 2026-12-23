"""Draw and repair an illustrative fork and join with editable captions."""

import argparse
import subprocess
import sys
from pathlib import Path

from publication_scheme import compose, sha256, write_json


def build(directory: Path) -> int:
    directory.mkdir()
    atoms, bonds, blocks = [], [], []
    # A and D are shared by both paths. Start slightly off the intended grid.
    cells = [(0, 1, 20, 104), (1, 0, 192, 26), (1, 2, 182, 181), (2, 1, 358, 96)]
    for column, row, x, y in cells:
        first = len(atoms)
        pair = [first, first + 1]
        for i in pair:
            atoms.append(
                {
                    "id": i,
                    "element": f"R{i + 1}",
                    "explicit_label": True,
                    "x": x + 30 * (i - first),
                    "y": y,
                    "color": "#202936",
                }
            )
        bonds.append({"a": first, "b": first + 1, "order": 1, "color": "#202936"})
        blocks.append({"atoms": pair, "column": column, "row": row})

    arrows, edges = [], []
    for start, end, x, y in [
        (0, 1, 81, 89),
        (0, 2, 75, 117),
        (1, 3, 248, 35),
        (2, 3, 242, 165),
    ]:
        dy = 50 if blocks[end]["row"] > blocks[start]["row"] else -50
        edges.append({"arrow": len(arrows), "from": start, "to": end})
        arrows.append(
            {
                "kind": "arrow",
                "start": [x, y],
                "end": [x + 80, y + dy],
                "color": "#364962",
            }
        )

    # Deliberately obscure the structures before moving the notes into place.
    notes = [
        {
            "x": 15,
            "y": 94,
            "style": {"font_size": 12},
            "runs": [
                {"text": "Start "},
                {"text": "A", "style": {"font_weight": 700, "color": "#245caa"}},
            ],
        },
        {"x": 187, "y": 16, "text": "Cool", "style": {"font_size": 12}},
        {"x": 177, "y": 171, "text": "Warm", "style": {"font_size": 12}},
    ]
    source = compose(
        directory,
        "source",
        {
            "atoms": atoms,
            "bonds": bonds,
            "arrows": arrows,
            "notes": notes,
            "settings": {"bond_length_px": 30, "text_font_size": 12},
        },
    )
    layout = directory / "route.json"
    write_json(
        layout,
        {
            "format": "chemvas-route-layout",
            "version": 1,
            "source_sha256": sha256(source),
            "blocks": blocks,
            "edges": edges,
            "notes": [
                {"note": 0, "block": 0, "side": "below"},
                {"note": 1, "arrow": 0, "side": "above"},
                {"note": 2, "arrow": 1, "side": "below"},
            ],
        },
    )
    return subprocess.run(
        [
            sys.executable,
            Path(__file__).with_name("repair_route.py"),
            source,
            "--layout",
            layout,
            "--width-mm",
            "160",
            "--min-font-pt",
            "6",
            "--output-dir",
            directory / "repaired",
        ],
        timeout=180,
        check=False,
    ).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    try:
        raise SystemExit(build(parser.parse_args().output_dir.absolute()))
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"branching example: {exc}\n")

"""Draw and align two illustrative three-block rows with symbolic R labels."""

import argparse
import subprocess
import sys
from pathlib import Path

from publication_scheme import compose, sha256, write_json


def build(directory: Path) -> int:
    directory.mkdir()
    atoms, bonds, arrows, rows = [], [], [], []
    for row, offsets in enumerate(((4, -5, 2), (-3, 6, -4))):
        blocks, indices = [], []
        axis = row * 100
        for column, offset in enumerate(offsets):
            x = column * 160 + row * 12
            first = len(atoms)
            for i in (first, first + 1):
                atoms.append(
                    {
                        "id": i,
                        "element": f"R{i + 1}",
                        "explicit_label": True,
                        "x": x + 30 * (i - first),
                        "y": axis + offset,
                        "color": "#000000",
                    }
                )
            bonds.append(
                {
                    "a": first,
                    "b": first + 1,
                    "order": 1,
                    "style": "single",
                    "color": "#000000",
                }
            )
            blocks.append({"atoms": [first, first + 1]})
            if column < 2:
                indices.append(len(arrows))
                arrows.append(
                    {
                        "kind": "arrow",
                        "start": [x + 60, axis],
                        "end": [x + 130, axis],
                        "color": "#000000",
                        "labels": {"above": f"Step {len(arrows) + 1}"},
                    }
                )
        rows.append({"blocks": blocks, "arrows": indices})

    source = compose(
        directory,
        "source",
        {
            "atoms": atoms,
            "bonds": bonds,
            "arrows": arrows,
            "settings": {"bond_length_px": 30, "text_font_size": 12},
        },
    )
    layout = directory / "layout.json"
    write_json(
        layout,
        {
            "format": "chemvas-scheme-layout",
            "version": 1,
            "source_sha256": sha256(source),
            "rows": rows,
        },
    )
    return subprocess.run(
        [
            sys.executable,
            Path(__file__).with_name("repair_scheme.py"),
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
        parser.exit(2, f"multistep example: {exc}\n")

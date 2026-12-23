"""List, extract and replace pages of a multipage CDXML without overwriting.

Usage:
  python examples/cdxml_pages.py list SOURCE
  python examples/cdxml_pages.py extract SOURCE --page N --output NEW
  python examples/cdxml_pages.py replace SOURCE --page N --edited PAGE \
--source-sha256 DIGEST --output NEW

Pages are numbered from 1. Reports are JSON on stdout. Output paths must not
exist. Exit 0 on success or 2 on error; nothing is written on error.

An extracted page records SOURCE's SHA-256 and its page number; replace
refuses a page extracted from another page or another version of SOURCE.
"""

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from chemvas.domain.document import MAX_DOCUMENT_BYTES
from chemvas.features.cdxml_pages import replace_page, split_pages

DIGEST = re.compile("[0-9a-f]{64}")


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def read(path: Path) -> bytes:
    if not path.is_file():
        raise ValueError(f"Not a regular file: {path}")
    with path.open("rb") as stream:
        raw = stream.read(MAX_DOCUMENT_BYTES + 1)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"{path} exceeds the {MAX_DOCUMENT_BYTES}-byte limit")
    return raw


def write_new(path: Path, raw: bytes) -> None:
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"Output exceeds the {MAX_DOCUMENT_BYTES}-byte limit")
    stream = path.open("xb")  # Fails, even through a symlink, if path exists.
    try:
        with stream:
            stream.write(raw)
    except OSError:
        path.unlink(missing_ok=True)
        raise


def page_index(pages: list[bytes], number: int) -> int:
    if not 1 <= number <= len(pages):
        raise ValueError(f"--page must be between 1 and {len(pages)}, got {number}")
    return number - 1


def page_elements(pages: list[bytes]) -> list[bytes]:
    """The ``<page>`` element of each split page, on its own.

    Whole split pages also hold the shared tables, which a replacement may
    extend, and provenance bound to the whole source, so they are not compared.
    """
    elements: list[bytes] = []
    for page in pages:
        element = ET.fromstring(page).find("page")
        if element is None:
            raise ValueError("split_pages returned a document without a page")
        element.tail = None
        elements.append(ET.tostring(element, encoding="utf-8"))
    return elements


def summarize(raw: bytes, pages: list[bytes]) -> dict[str, object]:
    return {"source_sha256": sha256(raw), "page_count": len(pages)}


def list_pages(args: argparse.Namespace) -> dict[str, object]:
    raw = read(args.source)
    pages = split_pages(raw)
    entries = [
        {"page": number, "sha256": sha256(page), "bytes": len(page)}
        for number, page in enumerate(pages, 1)
    ]
    return {**summarize(raw, pages), "pages": entries}


def extract_page(args: argparse.Namespace) -> dict[str, object]:
    raw = read(args.source)
    pages = split_pages(raw)
    page = pages[page_index(pages, args.page)]
    write_new(args.output, page)
    return {
        **summarize(raw, pages),
        "page": args.page,
        "output": str(args.output),
        "output_sha256": sha256(page),
    }


def replace_one(args: argparse.Namespace) -> dict[str, object]:
    raw = read(args.source)
    expected = args.source_sha256.lower()
    if not DIGEST.fullmatch(expected):
        raise ValueError("--source-sha256 must be 64 hexadecimal digits")
    if expected != sha256(raw):
        raise ValueError(f"Stale --source-sha256: {args.source} is {sha256(raw)}")
    pages = split_pages(raw)
    index = page_index(pages, args.page)
    result = replace_page(raw, index, read(args.edited))
    revised = split_pages(result)
    before, after = page_elements(pages), page_elements(revised)
    if len(after) != len(before) or any(
        i != index and old != new
        for i, (old, new) in enumerate(zip(before, after, strict=True))
    ):
        raise ValueError("replace_page changed pages other than the selected one")
    write_new(args.output, result)
    return {
        **summarize(raw, pages),
        "page": args.page,
        "output": str(args.output),
        "output_sha256": sha256(result),
        "page_sha256": sha256(revised[index]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="print page count and digests")
    extract = commands.add_parser("extract", help="write one page to a new file")
    replace = commands.add_parser("replace", help="write a new multipage file")
    for command in (listing, extract, replace):
        command.add_argument("source", type=Path)
    for command in (extract, replace):
        command.add_argument("--page", required=True, type=int)
        command.add_argument("--output", required=True, type=Path)
    replace.add_argument("--edited", required=True, type=Path)
    replace.add_argument("--source-sha256", required=True)
    args = parser.parse_args()
    run = {"list": list_pages, "extract": extract_page, "replace": replace_one}
    try:
        report = run[args.command](args)
    except (OSError, ValueError, ET.ParseError) as exc:
        parser.exit(2, f"cdxml_pages: {exc}\n")
    sys.stdout.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

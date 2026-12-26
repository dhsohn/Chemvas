import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples" / "cdxml_pages.py"

PAGE = """  <page id="{page}" BoundingBox="0 0 400 400" Width="400" Height="400">
    <fragment id="{fragment}">
      <n id="{first}" p="{x} {y}"/>
      <n id="{second}" p="{x2} {y}" Element="8"/>
      <b id="{bond}" B="{first}" E="{second}"/>
    </fragment>
  </page>
"""
TWO_PAGES = (
    '<?xml version="1.0" encoding="UTF-8" ?>\n<CDXML BoundingBox="0 0 400 400">\n'
    + PAGE.format(page=1, fragment=2, first=3, second=4, bond=5, x=100, x2=130, y=100)
    + PAGE.format(page=6, fragment=7, first=8, second=9, bond=10, x=200, x2=230, y=200)
    + "</CDXML>\n"
)


def run(*args):
    return subprocess.run(
        [sys.executable, SCRIPT, *map(str, args)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "app")},
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        check=False,
    )


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def atoms(raw):
    return [[n.get("id"), n.get("p")] for n in ET.fromstring(raw).iter("n")]


def page_elements(raw):
    pages = ET.fromstring(raw).findall("page")
    for page in pages:
        page.tail = None
    return [ET.tostring(page) for page in pages]


def replace(source, page, edited, sha, output):
    return run(
        "replace",
        source,
        "--page",
        page,
        "--edited",
        edited,
        "--source-sha256",
        sha,
        "--output",
        output,
    )


def assert_refused(result, output, message):
    assert result.returncode == 2
    assert message in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "two.cdxml"
    path.write_text(TWO_PAGES, encoding="utf-8")
    return path


def test_list(source):
    result = run("list", source)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["page_count"] == 2
    assert report["source_sha256"] == digest(source.read_bytes())
    assert [p["page"] for p in report["pages"]] == [1, 2]
    assert all(len(p["sha256"]) == 64 and p["bytes"] for p in report["pages"])


def test_extract_edit_replace(source, tmp_path):
    original = source.read_bytes()
    page = tmp_path / "page2.cdxml"
    result = run("extract", source, "--page", 2, "--output", page)
    assert result.returncode == 0, result.stderr
    extracted = page.read_bytes()
    assert json.loads(result.stdout)["output_sha256"] == digest(extracted)
    assert len(ET.fromstring(extracted).findall("page")) == 1
    assert atoms(extracted) == [["8", "200 200"], ["9", "230 200"]]
    assert ET.fromstring(extracted).get("ChemvasPageSource") == (
        f"{digest(original)}:2"
    )

    edited = tmp_path / "edited.cdxml"
    edited.write_bytes(extracted.replace(b'p="230 200"', b'p="260 200"'))
    revised = tmp_path / "revised.cdxml"
    result = run(
        "replace",
        source,
        "--page",
        2,
        "--edited",
        edited,
        "--source-sha256",
        digest(original),
        "--output",
        revised,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["page_count"] == 2
    assert report["output_sha256"] == digest(revised.read_bytes())
    assert atoms(revised.read_bytes()) == [
        ["3", "100 100"],
        ["4", "130 100"],
        ["8", "200 200"],
        ["9", "260 200"],
    ]
    assert source.read_bytes() == original
    assert b"ChemvasPageSource" not in revised.read_bytes()

    listing = json.loads(run("list", revised).stdout)
    assert listing["page_count"] == 2
    before, after = page_elements(original), page_elements(revised.read_bytes())
    assert after[0] == before[0]
    assert after[1] != before[1]


def test_stale_digest(source, tmp_path):
    page = tmp_path / "page1.cdxml"
    assert run("extract", source, "--page", 1, "--output", page).returncode == 0
    output = tmp_path / "revised.cdxml"
    for bad in ("0" * 64, "not-a-digest"):
        result = run(
            "replace",
            source,
            "--page",
            1,
            "--edited",
            page,
            "--source-sha256",
            bad,
            "--output",
            output,
        )
        assert result.returncode == 2
        assert "--source-sha256" in result.stderr
        assert "Traceback" not in result.stderr
        assert not output.exists()


def test_never_overwrites(source, tmp_path):
    output = tmp_path / "existing.cdxml"
    output.write_bytes(b"keep")
    original = source.read_bytes()
    result = run("extract", source, "--page", 1, "--output", output)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    assert output.read_bytes() == b"keep"
    assert source.read_bytes() == original

    result = run("extract", source, "--page", 1, "--output", source)
    assert result.returncode == 2
    assert source.read_bytes() == original


@pytest.mark.parametrize("page", ["0", "3", "-1"])
def test_page_out_of_range(source, tmp_path, page):
    output = tmp_path / "page.cdxml"
    result = run("extract", source, "--page", page, "--output", output)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    assert not output.exists()


def test_invalid_input_is_reported(tmp_path):
    bad = tmp_path / "bad.cdxml"
    bad.write_bytes(b"not xml")
    result = run("list", bad)
    assert result.returncode == 2
    assert "cdxml_pages:" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout

    result = run("list", tmp_path / "missing.cdxml")
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_page_from_another_page_is_refused(source, tmp_path):
    page = tmp_path / "page1.cdxml"
    assert run("extract", source, "--page", 1, "--output", page).returncode == 0
    output = tmp_path / "revised.cdxml"

    result = replace(source, 2, page, digest(source.read_bytes()), output)

    assert_refused(result, output, "page 1, not page 2")


def test_page_extracted_before_a_newer_source_edit_is_refused(source, tmp_path):
    page = tmp_path / "page1.cdxml"
    assert run("extract", source, "--page", 1, "--output", page).returncode == 0
    source.write_text(TWO_PAGES.replace('p="100 100"', 'p="110 100"'), "utf-8")
    output = tmp_path / "revised.cdxml"

    # The digest given is the current one; the page still predates it.
    result = replace(source, 1, page, digest(source.read_bytes()), output)

    assert_refused(result, output, "different version")


def test_added_shared_font_is_accepted(tmp_path):
    source = tmp_path / "fonts.cdxml"
    source.write_text(
        TWO_PAGES.replace(
            '<CDXML BoundingBox="0 0 400 400">\n',
            '<CDXML BoundingBox="0 0 400 400">\n'
            '  <fonttable><font id="30" name="Arial"/></fonttable>\n',
        ),
        encoding="utf-8",
    )
    original = source.read_bytes()
    page = tmp_path / "page1.cdxml"
    assert run("extract", source, "--page", 1, "--output", page).returncode == 0
    root = ET.fromstring(page.read_bytes())
    ET.SubElement(root.find("fonttable"), "font", id="31", name="Times")
    edited = tmp_path / "edited.cdxml"
    edited.write_bytes(ET.tostring(root, encoding="utf-8"))
    output = tmp_path / "revised.cdxml"

    result = replace(source, 1, edited, digest(original), output)

    assert result.returncode == 0, result.stderr
    revised = output.read_bytes()
    fonts = ET.fromstring(revised).find("fonttable")
    assert [font.get("id") for font in fonts] == ["30", "31"]
    assert page_elements(revised) == page_elements(original)

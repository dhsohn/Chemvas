"""Release selection, update deferral and rollback for the local macOS installer."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import plistlib
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "packaging/macos/updater.py"
spec = importlib.util.spec_from_file_location("chemvas_macos_updater", MODULE)
assert spec and spec.loader
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
WHEEL = {"packagetype": "bdist_wheel", "yanked": False}


def test_selects_only_newer_available_stable_wheels():
    releases = {
        "0.9.0": [WHEEL],
        "0.10.1": [WHEEL],
        "0.11.0": [{**WHEEL, "yanked": True}],
        "0.12.0": [{"packagetype": "sdist", "yanked": False}],
        "1.0.0b1": [WHEEL],
        "1.0.0.post1": [WHEEL],
    }
    assert updater.newest_release("0.10.0", releases) == "0.10.1"
    assert updater.newest_release("1.0.0", releases) == "1.0.0"


def write_app(app, version, bundle_id=updater.BUNDLE_ID):
    contents = app / "Contents"
    contents.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": bundle_id,
                "CFBundleShortVersionString": version,
            }
        )
    )


def test_refuses_unrelated_bundle(tmp_path):
    write_app(tmp_path, "0.31.1", "example.not-chemvas")
    with pytest.raises(ValueError, match="Not a Chemvas"):
        updater.bundle_version(tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="The Mac updater uses POSIX file locks.")
@pytest.mark.parametrize(
    "case", ["current", "open", "bad-build", "bad-install", "upgrade"]
)
def test_update_lifecycle(tmp_path, monkeypatch, case):
    app = tmp_path / "Chemvas.app"
    support = tmp_path / "support"
    support.mkdir()
    write_app(app, "0.31.1")
    latest = "0.31.1" if case == "current" else "0.31.2"
    response = json.dumps({"releases": {latest: [WHEEL]}}).encode()
    monkeypatch.setattr(
        updater.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(response)
    )
    monkeypatch.setattr(updater, "ensure_idle", lambda app: None)
    built = []

    def build(args, **kwargs):
        _, _, version, candidate = args
        built.append(version)
        write_app(candidate, version)

    def verify(path, version, *, installed=False):
        assert updater.bundle_version(path) == version
        if (case == "bad-install" and installed) or (
            case == "bad-build" and path != app
        ):
            raise ValueError("invalid candidate")

    def exchange(left, right):
        parking = tmp_path / "parked"
        left.rename(parking)
        right.rename(left)
        parking.rename(right)

    monkeypatch.setattr(updater.subprocess, "run", build)
    monkeypatch.setattr(updater, "verify", verify)
    monkeypatch.setattr(updater, "exchange", exchange)
    if case == "open":
        with (
            updater.exclusive(support / "install.lock"),
            pytest.raises(updater.BusyError),
        ):
            updater.update(app, support)
    elif case.startswith("bad-"):
        with pytest.raises(ValueError, match="invalid candidate"):
            updater.update(app, support)
    else:
        assert updater.update(app, support) is (case == "upgrade")

    assert built == ([] if case in {"current", "open"} else [latest])
    assert updater.bundle_version(app) == (latest if case == "upgrade" else "0.31.1")
    assert not list(tmp_path.glob(".chemvas-update-*"))

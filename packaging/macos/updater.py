"""Update an enrolled, user-writable Chemvas.app from stable PyPI wheels."""

from __future__ import annotations

import ctypes
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from contextlib import contextmanager
from pathlib import Path

APP = Path("/Applications/Chemvas.app")
BUNDLE_ID = "com.dhsohn.chemvas"
SUPPORT = Path.home() / "Library/Application Support/ChemvasUpdater"
PACKAGE_INDEX = "https://pypi.org/pypi/chemvas/json"


class BusyError(RuntimeError):
    """An open application or another update owns the lock."""


def version_key(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", version):
        raise ValueError(
            f"Expected a numeric major.minor.patch version, got {version!r}"
        )
    return tuple(map(int, version.split(".")))


def newest_release(current: str, releases: dict) -> str:
    newest = current
    for version, files in releases.items():
        try:
            key = version_key(version)
        except ValueError:
            continue
        if key > version_key(newest) and any(
            f.get("packagetype") == "bdist_wheel" and f.get("yanked") is False
            for f in files
        ):
            newest = version
    return newest


def bundle_version(app: Path) -> str:
    if app.is_symlink() or app.resolve() != app.parent.resolve() / app.name:
        raise ValueError(f"Refusing redirected app: {app}")
    with (app / "Contents/Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if info.get("CFBundleIdentifier") != BUNDLE_ID:
        raise ValueError(f"Not a Chemvas app: {app}")
    version = info["CFBundleShortVersionString"]
    version_key(version)
    return version


def verify(app: Path, version: str, *, installed: bool = False) -> None:
    if bundle_version(app) != version:
        raise ValueError(f"Expected Chemvas {version} at {app}")
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True
    )
    # The updater holds the install lock after the swap. Check the actual
    # runtime directly; the GUI/CLI launcher has already passed its staged smoke.
    command = (
        [app / "Contents/Resources/runtime/bin/python", "-I", "-B", "-m", "chemvas"]
        if installed
        else [app / "Contents/MacOS/Chemvas"]
    )
    output = subprocess.check_output([*command, "--version"], text=True, timeout=30)
    if output.strip() != f"chemvas {version}":
        raise ValueError(f"Unexpected Chemvas version at {app}: {output.strip()}")


@contextmanager
def exclusive(path: Path):
    import fcntl

    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BusyError(
                f"Chemvas is busy, deferring update ({path.name})."
            ) from exc
        yield
    finally:
        os.close(fd)


def ensure_idle(app: Path) -> None:
    # Also covers the previous wheel launcher and processes of this user
    # which bypassed the GUI/CLI launcher.
    result = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-t", "+D", app],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.stdout.strip():
        raise BusyError("Chemvas is in use; the update will retry later.")
    if result.returncode != 1 or result.stderr.strip():
        raise RuntimeError(
            f"Could not confirm Chemvas is idle: {result.stderr.strip()}"
        )


def exchange(left: Path, right: Path) -> None:
    swap = ctypes.CDLL(None, use_errno=True).renamex_np
    swap.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    if swap(os.fsencode(left), os.fsencode(right), 2):  # RENAME_SWAP
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def update(app: Path, support: Path, *, migrate: bool = False) -> bool:
    with exclusive(support / "updater.lock"):
        return update_locked(app, support, migrate=migrate)


def update_locked(app: Path, support: Path, *, migrate: bool = False) -> bool:
    current = bundle_version(app)
    with urllib.request.urlopen(PACKAGE_INDEX, timeout=30) as response:
        latest = newest_release(current, json.load(response)["releases"])
    if current == latest and not migrate:
        print(f"Chemvas {current} is current.")
        return False
    verify(app, current)
    with exclusive(support / "install.lock"):
        ensure_idle(app)
    work = Path(tempfile.mkdtemp(prefix=".chemvas-update-", dir=app.parent))
    candidate = work / "Chemvas.app"
    preserve_backup = False
    try:
        subprocess.run(
            ["/bin/bash", support / "build.sh", latest, candidate],
            env={**os.environ, "UV_BIN": str(support / "uv")},
            check=True,
        )
        verify(candidate, latest)
        with exclusive(support / "install.lock"):
            if bundle_version(app) != current:
                raise RuntimeError("The installed app changed during the build.")
            ensure_idle(app)
            exchange(app, candidate)
            preserve_backup = True
            try:
                verify(app, latest, installed=True)
            except BaseException:
                # If rollback itself fails, retain the old app for recovery.
                exchange(app, candidate)
                preserve_backup = False
                raise
            preserve_backup = False
    finally:
        if preserve_backup:
            print(f"Previous installation retained at {candidate}", file=sys.stderr)
        else:
            shutil.rmtree(work)
    print(f"Installed standalone Chemvas {latest}.")
    return True


if __name__ == "__main__":
    try:
        update(APP, SUPPORT)
    except BusyError as error:
        print(error)

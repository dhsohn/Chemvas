"""Keep an enrolled installation in place for the lifetime of a GUI or CLI session."""

import fcntl
import os
import runpy
import sys
from pathlib import Path

support = Path.home() / "Library/Application Support/ChemvasUpdater"
if (support / "owner").is_file():
    lock = os.open(
        support / "install.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    fcntl.flock(lock, fcntl.LOCK_SH)
sys.argv[0] = "chemvas"
runpy.run_module("chemvas", run_name="__main__", alter_sys=False)

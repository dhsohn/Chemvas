"""Enroll the local Chemvas.app in per-user macOS release updates."""

from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import updater

LABEL = "com.dhsohn.chemvas.update"
AGENT = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
SOURCE = Path(__file__).resolve().parent
RECEIPT = updater.SUPPORT / "owner"
# The same fixed inventory is used for installation and removal.
PAYLOAD = (
    "install.sh",
    "install.py",
    "updater.py",
    "build.sh",
    "launcher.py",
    "Info.plist.in",
    "chemvas.icns",
)


def atomic_copy(source: Path, target: Path) -> None:
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        shutil.copy2(source, temp)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def agent_plist() -> bytes:
    support = updater.SUPPORT
    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": [
                str(support / "uv"),
                "run",
                "--no-project",
                "--no-config",
                "--managed-python",
                "--python",
                "3.13",
                "--",
                "python",
                "-I",
                "-B",
                str(support / "updater.py"),
            ],
            "RunAtLoad": True,
            "StartInterval": 21600,
            "ProcessType": "Background",
            "WorkingDirectory": str(support),
            "StandardOutPath": str(support / "update.log"),
            "StandardErrorPath": str(support / "update.log"),
        }
    )


def unload(domain: str) -> None:
    target = f"{domain}/{LABEL}"
    status = subprocess.run(["/bin/launchctl", "print", target], capture_output=True)
    if status.returncode == 0:
        subprocess.run(["/bin/launchctl", "bootout", target], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--migrate-existing", action="store_true")
    flags.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    support = updater.SUPPORT
    domain = f"gui/{os.getuid()}"
    if sys.platform != "darwin" or os.getuid() == 0:
        parser.error("Run as the signed-in macOS user.")
    support.parent.mkdir(parents=True, exist_ok=True)
    # Serialize enrollment even before its owned directory exists.
    with updater.exclusive(support.parent / f".{LABEL}.lock"):
        configure(support, domain, args, parser)


def configure(
    support: Path,
    domain: str,
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    if support.is_symlink() or RECEIPT.is_symlink() or AGENT.is_symlink():
        parser.error("Refusing redirected updater installation.")
    enrolled = RECEIPT.is_file() and RECEIPT.read_text().strip() == LABEL
    if AGENT.exists() and (not enrolled or AGENT.read_bytes() != agent_plist()):
        parser.error(f"Refusing to overwrite an unrelated LaunchAgent at {AGENT}.")
    if support.exists() and not enrolled:
        parser.error(
            f"Refusing to take ownership of an existing directory at {support}."
        )

    if args.uninstall:
        if not enrolled:
            parser.error("The updater is not installed.")
        with updater.exclusive(support / "updater.lock"):
            unload(domain)
            AGENT.unlink(missing_ok=True)
            for name in (*PAYLOAD, "uv"):
                (support / name).unlink(missing_ok=True)
        # Retain the lock inodes, receipt and log. Running apps may use them.
        print("Automatic updates disabled. The installed app is still available.")
        return

    if not enrolled and not args.migrate_existing:
        parser.error(
            "Use --migrate-existing to update this installation for the first time."
        )
    current = updater.bundle_version(updater.APP)
    updater.verify(updater.APP, current)
    uv = Path(os.environ["UV_BIN"])
    if not uv.is_absolute() or not os.access(uv, os.X_OK):
        parser.error("UV_BIN must identify an absolute executable path.")
    sources = {name: SOURCE / name for name in PAYLOAD}
    if not sources["chemvas.icns"].is_file():
        sources["chemvas.icns"] = SOURCE.parent / "icons/chemvas.icns"
    for path in sources.values():
        if not path.is_file():
            parser.error(f"Missing updater resource: {path}")
    if not enrolled:
        with tempfile.TemporaryDirectory(dir=support.parent) as staging:
            owned = Path(staging) / support.name
            owned.mkdir(mode=0o700)
            (owned / RECEIPT.name).write_text(LABEL + "\n")
            owned.rename(support)
    with updater.exclusive(support / "updater.lock"):
        for name, source in {**sources, "uv": uv}.items():
            atomic_copy(source, support / name)
        if args.migrate_existing:
            updater.update_locked(updater.APP, support, migrate=True)
        elif not (updater.APP / "Contents/Resources/launcher.py").is_file():
            parser.error("Retry with --migrate-existing to complete migration.")
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=AGENT.parent, delete=False) as tmp:
            tmp.write(agent_plist())
        os.replace(tmp.name, AGENT)
        unload(domain)
        subprocess.run(["/bin/launchctl", "bootstrap", domain, AGENT], check=True)
    print(f"Enabled {LABEL} at login and every six hours.")


if __name__ == "__main__":
    main()

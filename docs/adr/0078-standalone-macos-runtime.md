# ADR 0078: Bundle the macOS runtime and update from stable wheels

- Status: Accepted
- Date: 2026-12-11

## Problem

A local Chemvas.app built on a Homebrew Python environment can lose its
interpreter when that installation is removed or upgraded. Publishing a wheel
to PyPI also leaves an existing app on its previous version.

## Decision

The [local macOS installer](../../packaging/macos/README.md) embeds a
relocatable CPython runtime and the wheel's dependencies. Users can enroll a
writable installation on Apple Silicon in updates. A per-user LaunchAgent
uses a private uv executable to build a signed candidate from the next stable
PyPI wheel. Replacement uses an atomic directory exchange after an idle check.
A failed post-install check restores the previous app.

## Verification and limits

[Updater tests](../../tests/test_macos_updater.py) cover release selection,
deferral, candidate verification and rollback. Native acceptance includes
strict signature verification and opening a CDXML document with access to the
Homebrew runtime denied. The build and update checks require network access.
Public installer distribution follows the [desktop acceptance policy](../RELEASE_ACCEPTANCE.md).

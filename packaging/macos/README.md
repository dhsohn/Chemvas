# Standalone Chemvas on Apple Silicon

The local macOS installer bundles CPython, Qt, RDKit and Chemvas in
`/Applications/Chemvas.app`. GUI and CLI launches use the bundled interpreter.
The local build is ad hoc signed. Public DMG distribution follows the separate
[desktop release acceptance policy](../../docs/RELEASE_ACCEPTANCE.md).

## Enable updates on an existing installation

Quit Chemvas and run the following from the repository as the signed-in user.
The user must be able to replace the existing app in `/Applications`.

```sh
UV_BIN="$(command -v uv)" bash packaging/macos/install.sh --migrate-existing
```

The installer checks the current bundle identity and signature and builds its
standalone replacement from a published Chemvas wheel. The update tools get a
private copy of the standalone `uv` executable. Subsequent updates work after
the checkout is moved or removed. Application documents and user settings live
outside the bundle.

The per-user LaunchAgent checks PyPI at login and every six hours. When a
newer stable release has an available wheel, it builds a candidate beside the
app and checks its signature, version and CLI before swapping the bundles.
An open Chemvas session defers the replacement to a later check. A failed
post-install check restores the previous app. The agent writes its result to
`~/Library/Application Support/ChemvasUpdater/update.log`.

To check immediately, use:

```sh
launchctl kickstart "gui/$(id -u)/com.dhsohn.chemvas.update"
```

To disable automatic updates and keep the installed app:

```sh
bash "$HOME/Library/Application Support/ChemvasUpdater/install.sh" --uninstall
```

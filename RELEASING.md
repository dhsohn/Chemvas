# Releasing Chemvas

[한국어](RELEASING.ko.md)

Chemvas packages are published to [PyPI](https://pypi.org/project/chemvas/) via GitHub Actions using Trusted Publishing (OIDC). Pushing a `v*` tag triggers [`.github/workflows/release.yml`](.github/workflows/release.yml) to build and upload wheels and sdist.

Built distribution artifacts (wheels and sdist) contain the desktop Qt application and headless CLI. The frozen application spec ships the same application with Qt, icons, and license data. There is no chemistry extra to bundle, and no browser editor ([ADR 0068](docs/adr/0068-retire-browser-adapter.md)).

Version number is sourced from `chemvas.__version__` in [`app/chemvas/__init__.py`](app/chemvas/__init__.py). The unpublished candidate may be `0.25.0.dev0`. A Windows bundle and a `v*` tag require a numeric `major.minor.patch` value; `packaging/chemvas.spec` rejects any other form on Windows. Setting that number and moving the changelog section prepares a release. Tagging and publishing are a later step.

On enrolled Apple Silicon Macs, publishing the stable wheel to PyPI also makes it available to the local app updater. The updater builds and verifies an app with its own Python before replacing the installed copy. See [macOS installation and updates](packaging/macos/README.md).

## Stable desktop release gate

Before publishing the first stable desktop bundles, complete every target in
[desktop release acceptance](docs/RELEASE_ACCEPTANCE.md) using the
[public validation documents](examples/release-validation/README.md). The matrix
defines planned support, not completed installation validation. Keep the tested
artifact hashes and native results with the release.

## Release Steps

1. Update `__version__` in `app/chemvas/__init__.py`.
2. Update [`CHANGELOG.md`](CHANGELOG.md) by moving unreleased items to the new version section.
3. Run local `make check` and record platform, coverage and manual GUI verification.
   Open a PR, merge it into `main`, and ensure the quick CI checks pass on exact `main`.
   GitHub OS test suites are not run or required.
   Verify distribution artifacts locally:
   ```bash
   python -m build
   python scripts/verify_dist.py dist/*
   ```
   `python -m build` first builds the sdist, then builds the wheel from that sdist. `scripts/verify_dist.py` checks the artifact inventory and packaged build inputs; it does not itself execute a rebuild. CI checks real distribution artifacts and installed CLI behavior. Verify a frozen application separately before distributing that bundle.
4. Tag and push the release from exact `main`:

```bash
git checkout main && git pull
git tag -a v0.25.0 -m "Chemvas 0.25.0"
git push origin v0.25.0
```

5. Verify the published package in a clean environment:

```bash
python -m venv .release-check
.release-check/bin/python -m pip install "chemvas==0.25.0"
.release-check/bin/chemvas --version
.release-check/bin/chemvas
```

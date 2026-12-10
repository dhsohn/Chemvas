#!/bin/bash
set -euo pipefail
version=$1
app=$2
[[ $(uname -sm) == 'Darwin arm64' && $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $app == /*.app && ! -e $app && ! -L $app ]] || {
    echo "Requires Apple Silicon and a numeric version and unused absolute .app path." >&2
    exit 1
}
here=$(cd "$(dirname "$0")" && pwd -P)
work=$(mktemp -d "$(dirname "$app")/.chemvas-build-XXXXXX")
trap 'rm -rf "$work"' EXIT
bundle="$work/Chemvas.app"
res="$bundle/Contents/Resources"
mkdir -p "$res" "$bundle/Contents/MacOS"
"$UV_BIN" --no-config python install --no-bin 3.13
python=$("$UV_BIN" --no-config python find --system --managed-python 3.13)
prefix=$("$python" -I -B -c 'import sys; print(sys.base_prefix)')
/usr/bin/ditto "$prefix" "$res/runtime"
"$UV_BIN" --no-config pip install --link-mode copy --only-binary :all: --break-system-packages --python "$res/runtime/bin/python" --default-index https://pypi.org/simple "chemvas==$version"
# The optional ODBC, Postgres and Mimer SQL drivers depend on external client libraries.
plugins="$res/runtime/lib/python3.13/site-packages/PyQt6/Qt6/plugins/sqldrivers"
rm -f "$plugins/libqsqlodbc.dylib" "$plugins/libqsqlpsql.dylib" "$plugins/libqsqlmimer.dylib"
icon="$here/chemvas.icns"
[[ -f $icon ]] || icon="$here/../icons/chemvas.icns"
cp "$icon" "$res/chemvas.icns"
cp "$here/launcher.py" "$res/launcher.py"
cat > "$bundle/Contents/MacOS/Chemvas" <<'LAUNCH'
#!/bin/zsh -f
set -eu
resources="${0:A:h:h}/Resources"
exec "$resources/runtime/bin/python" -I -B -c 'import runpy, sys; from pathlib import Path; runpy.run_path(str(Path(sys.executable).parents[2] / "launcher.py"), run_name="__main__")' "$@"
LAUNCH
chmod +x "$bundle/Contents/MacOS/Chemvas"
sed "s/@VERSION@/$version/g" "$here/Info.plist.in" > "$bundle/Contents/Info.plist"
"$res/runtime/bin/python" -I -B - "$bundle" <<'PYTHON'
import sys
from pathlib import Path

bundle = Path(sys.argv[1]).resolve()
for path in bundle.rglob("*"):
    if path.is_symlink():
        if path.readlink().is_absolute() or not path.resolve(strict=True).is_relative_to(bundle):
            raise SystemExit(f"Nonrelocatable symlink: {path}")
PYTHON
/usr/bin/codesign --force --sign - "$bundle"
/usr/bin/codesign --verify --deep --strict "$bundle"
mv "$bundle" "$app"

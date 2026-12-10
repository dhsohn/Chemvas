#!/bin/bash
set -euo pipefail

fail() {
    printf 'Chemvas updater: %s\n' "$*" >&2
    exit 1
}

[[ $(uname -s) == Darwin ]] || fail 'This installer requires macOS.'
[[ $# == 0 || ( $# == 1 && ( $1 == --migrate-existing || $1 == --uninstall ) ) ]] \
    || fail 'Usage: bash install.sh [--migrate-existing|--uninstall]'

source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
support="$HOME/Library/Application Support/ChemvasUpdater"

if [[ -n ${UV_BIN:-} ]]; then
    [[ $UV_BIN == /* && -f $UV_BIN && -x $UV_BIN ]] \
        || fail 'UV_BIN must name an absolute, executable standalone uv binary.'
elif [[ ${1:-} == --uninstall && -x $support/uv && ! -L $support/uv ]]; then
    UV_BIN="$support/uv"
else
    fail 'Set UV_BIN to the absolute path of a standalone uv binary.'
fi

export UV_BIN PYTHONDONTWRITEBYTECODE=1
exec "$UV_BIN" run --no-project --managed-python --python 3.13 --no-config \
    "$source_dir/install.py" "$@"

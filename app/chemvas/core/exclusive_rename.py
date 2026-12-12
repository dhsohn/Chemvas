"""Exclusive atomic rename: move a file without ever replacing the destination.

Darwin uses ``renamex_np(RENAME_EXCL)``, Linux ``renameat2(RENAME_NOREPLACE)``
and Windows ``os.rename`` (``MoveFileExW`` without replace). A collision is the
primitive's own EEXIST; callers never exists-check first (ADR 0079).
"""

from __future__ import annotations

import ctypes
import errno
import os
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_AT_FDCWD = -100
_RENAME_NOREPLACE = 1
_RENAME_EXCL = 4


def _unsupported(reason: str, destination: Path) -> OSError:
    message = f"exclusive rename unavailable: {reason}"
    return OSError(errno.ENOTSUP, message, os.fspath(destination))


def exclusive_rename(source: Path, destination: Path) -> None:
    """Move ``source`` to ``destination`` only if it is absent.

    Raises ``FileExistsError`` on a collision and ``OSError`` otherwise; a
    platform or libc without the primitive raises ``OSError(ENOTSUP)`` before
    anything moves, so callers fail closed instead of replacing.
    """
    if sys.platform == "win32":
        os.rename(source, destination)
        return
    src, dst = os.fsencode(source), os.fsencode(destination)
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "darwin":
            call = libc.renamex_np
            call.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
            args: tuple[object, ...] = (src, dst, _RENAME_EXCL)
        elif sys.platform.startswith("linux"):
            call = libc.renameat2
            call.argtypes = [
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            ]
            args = (_AT_FDCWD, src, _AT_FDCWD, dst, _RENAME_NOREPLACE)
        else:
            raise _unsupported(sys.platform, destination)
        call.restype = ctypes.c_int
    except (AttributeError, OSError) as exc:
        if isinstance(exc, OSError) and exc.errno == errno.ENOTSUP:
            raise
        raise _unsupported(str(exc), destination) from exc
    if call(*args) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), os.fspath(destination))

"""Temporary working directories whose cleanup cannot replace the error leaving them.

On Windows the cleanup runs at the end of the with-block and raises if a child process
that was killed still holds a handle. That error then replaces whatever was already
propagating, so a cancelled job comes out as an OSError traceback instead of the named
cancellation the caller is waiting for. The directory is scratch space: losing it is a
nuisance, losing the reason the job stopped is a defect.
"""
from __future__ import annotations

import contextlib
import tempfile

from .errors import StateUnwritableError


@contextlib.contextmanager
def work_directory(prefix: str, dir: str | None = None):
    try:
        try:
            manager = tempfile.TemporaryDirectory(prefix=prefix, dir=dir,
                                                  ignore_cleanup_errors=True)
        except TypeError:        # Python < 3.10 has no ignore_cleanup_errors
            manager = tempfile.TemporaryDirectory(prefix=prefix, dir=dir)
    except OSError as exc:
        # A scratch directory that cannot be made is a fact about the machine - a
        # read-only state directory, a locked folder, a disk gone read-only - and it
        # arrives here as a bare OSError naming the path it tried. Reported as
        # internal_error it told the user this engine has a defect while their folder
        # was read-only, and state_unwritable, the code declared for exactly this
        # case, was unreachable for the most likely cause of it: the work directory
        # is made BESIDE the store (state.dir/ocr-tess-*) and not inside it
        # (state.dir/ocr), so a containment test against the store could never match.
        raise StateUnwritableError(
            f"a scratch directory cannot be made in {dir or 'the system temporary directory'}: "
            f"{exc}. That is a fact about the machine or the permissions, not about the "
            f"input") from None
    path = manager.__enter__()
    try:
        yield path
    finally:
        try:
            manager.__exit__(None, None, None)
        except OSError:
            # the scratch directory outlived the job; the job's own error, if any,
            # is what the caller needs to see
            pass

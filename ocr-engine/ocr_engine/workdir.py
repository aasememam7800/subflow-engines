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


@contextlib.contextmanager
def work_directory(prefix: str, dir: str | None = None):
    try:
        manager = tempfile.TemporaryDirectory(prefix=prefix, dir=dir,
                                              ignore_cleanup_errors=True)
    except TypeError:            # Python < 3.10 has no ignore_cleanup_errors
        manager = tempfile.TemporaryDirectory(prefix=prefix, dir=dir)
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

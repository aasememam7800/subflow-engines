"""Where the app keeps engine state, and where one job may write.

The app owns one state directory and gives each engine one subdirectory inside
it, named by the engine's own id. Nothing is ever written beside an engine's
code, nothing is invented in the user's home, and no engine chooses a path: the
layer creates the directory, checks it can be written, and passes it in.

A job gets a working directory of its own that has never been used before. Two
jobs never share one, even when they run at the same time and even when the
caller reuses a job id, because a shared working directory is how one job's clip
ends up inside another job's result.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import tempfile
import threading

WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} \
    | {f"LPT{i}" for i in range(1, 10)}

from . import errors
from .errors import EngineLinkError


def prepare_root(root: str | None) -> str:
    """The app's state directory, created if it is not there, or a clear refusal."""

    if not root or not str(root).strip():
        raise EngineLinkError(
            "no state directory was given: the app must name one and the layer "
            "creates it", errors.STATE_ROOT_MISSING)
    path = os.path.abspath(os.path.expanduser(str(root)))
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as exc:
        raise EngineLinkError(
            f"cannot create the state directory {errors.shown_path(path)}: "
            f"{exc.strerror or exc}",
            errors.STATE_NOT_WRITABLE, path=path) from exc
    problem = not_writable(path)
    if problem:
        raise EngineLinkError(
            f"the state directory {errors.shown_path(path)} cannot be written: {problem}",
            errors.STATE_NOT_WRITABLE, path=path)
    return path


def engine_dir(root: str, engine_id: str, engine_package: str | None = None) -> str:
    """`<root>/<engine id>`, created, writable, and never inside the engine."""

    path = os.path.join(os.path.abspath(root), _safe_name(engine_id))
    if engine_package:
        package = _real(engine_package)
        if _inside(path, package) or _inside(package, path):
            raise EngineLinkError(
                f"refusing to keep state at {errors.shown_path(path)}: that is "
                f"inside the engine package at "
                f"{errors.shown_path(package)}", errors.STATE_INSIDE_ENGINE,
                path=path, engine=package)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as exc:
        raise EngineLinkError(
            f"cannot create the engine state directory {errors.shown_path(path)}: "
            f"{exc.strerror or exc}", errors.STATE_NOT_WRITABLE, path=path) from exc
    problem = not_writable(path)
    if problem:
        raise EngineLinkError(
            f"the engine state directory {errors.shown_path(path)} cannot be "
            f"written: {problem}",
            errors.STATE_NOT_WRITABLE, path=path)
    return path


def workspace(base: str | None, root: str, job_id: str) -> str:
    """A working directory for one job that no other job has used.

    `base` is where the person asked for output; without one the job works under
    `<root>/jobs`. The directory is created fresh: an existing path is a refusal,
    never a reuse.
    """

    parent = os.path.abspath(os.path.expanduser(base)) if base else os.path.join(root, "jobs")
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as exc:
        raise EngineLinkError(
            f"cannot create the output directory {errors.shown_path(parent)}: "
            f"{exc.strerror or exc}",
            errors.STATE_NOT_WRITABLE, path=parent) from exc
    problem = not_writable(parent)
    if problem:
        raise EngineLinkError(
            f"the output directory {errors.shown_path(parent)} cannot be "
            f"written: {problem}",
            errors.STATE_NOT_WRITABLE, path=parent)
    stem = _safe_name(job_id) or "job"
    for _ in range(8):
        candidate = os.path.join(parent, f"{stem}-{secrets.token_hex(4)}")
        if os.path.exists(candidate):
            continue
        try:
            os.makedirs(candidate)
        except FileExistsError:
            continue
        except OSError as exc:
            raise EngineLinkError(
                f"cannot create the working directory {errors.shown_path(candidate)}: "
                f"{exc.strerror or exc}", errors.STATE_NOT_WRITABLE,
                path=candidate) from exc
        return candidate
    raise EngineLinkError(
        f"could not create a fresh working directory for "
        f"{errors.shown_path(stem)} under {errors.shown_path(parent)}",
        errors.WORKSPACE_EXISTS, path=parent)


def not_writable(path: str) -> str:
    """Why this directory cannot be written, or an empty string when it can."""

    if not os.path.isdir(path):
        return "it is not a directory"
    try:
        handle = tempfile.NamedTemporaryFile(dir=path, prefix=".probe-", delete=True)
        handle.close()
    except OSError as exc:
        return str(exc.strerror or exc)
    return ""


def tree_digest(path: str) -> str:
    """A digest of every file under a directory, so a test can prove it was untouched."""

    digest = hashlib.sha256()
    for base, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(base, name)
            digest.update(os.path.relpath(full, path).encode("utf-8"))
            digest.update(b"\0")
            try:
                with open(full, "rb") as handle:
                    while True:
                        block = handle.read(1 << 20)
                        if not block:
                            break
                        digest.update(block)
            except OSError:
                digest.update(b"<unreadable>")
            digest.update(b"\0")
    return digest.hexdigest()


def _safe_name(value: str) -> str:
    """A directory name for an engine id that cannot collide with another one.

    Two ids that sanitise to the same text (`engine/a`, `engine:a`, `engine-a`)
    must not share a directory, so a name that had to change carries a short
    digest of the original. A Windows device name is not a directory.
    """

    original = str(value or "")
    text = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in original)
    text = text.strip(".-")[:64] or "engine"
    if text != original:
        text = f"{text}-{hashlib.sha1(original.encode('utf-8')).hexdigest()[:8]}"
    if text.split(".")[0].upper() in WINDOWS_RESERVED:
        text = "_" + text
    return text


def _real(path: str) -> str:
    """A path with links resolved and, on Windows, one case."""

    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _inside(path: str, root: str) -> bool:
    target, base = _real(path), _real(root)
    return target == base or target.startswith(base + os.sep)


@contextlib.contextmanager
def lock(root: str, timeout: float = 600.0, on_wait=None, report=None):
    """One engine job at a time, across threads and across app instances.

    The engine state directory is shared, so two jobs writing into it at once is
    how one run's files land inside another's record. The lock is an OS file
    lock on `<root>/.engine-link.lock`: it is released when the process ends,
    even if it crashes, which a lock file with a pid in it is not.

    `on_wait` is called once, the first time the lock is found held, before the
    caller starts blocking. That is what lets a job say "waiting" while it
    waits, instead of showing nothing for however long the previous job takes.

    `report`, when given, is filled with the mechanisms that actually ran, by
    name. A record that says which lock held the state is the difference between
    "this branch executed and worked" and "this branch was never reached": on
    Windows the file lock is `msvcrt.locking` and nowhere else is that visible.
    """

    import time

    path = os.path.join(os.path.abspath(root), ".engine-link.lock")
    here = _thread_lock(path)
    handle = open(path, "a+b")
    started = time.monotonic()
    announced = False
    held = False
    mechanism = None
    try:
        while True:
            if here.acquire(blocking=False):
                try:
                    mechanism = _lock_file(handle)
                except OSError:
                    here.release()
                else:
                    held = True
                    break
            if not announced:
                announced = True
                if on_wait is not None:
                    try:
                        on_wait()
                    except Exception:          # a progress callback that raises
                        pass
            if time.monotonic() - started > timeout:
                raise EngineLinkError(
                    f"another job held the engine state at "
                    f"{errors.shown_path(path)} for more than "
                    f"{timeout:g}s", errors.STATE_LOCKED, path=path)
            time.sleep(0.05)
        if report is not None:
            report.update({"file": mechanism or "none",
                           "thread": "threading.Lock", "platform": os.name})
        yield path
    finally:
        try:
            if held:
                _unlock_file(handle)
        finally:
            handle.close()
            if held:
                here.release()


THREAD_LOCKS: dict = {}
THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: str) -> threading.Lock:
    """The lock for this state root inside this process.

    The file lock is the one that holds across app instances, and on POSIX it
    also holds between two threads of one process. Windows byte-range locks are
    taken by the process, and two handles in one process that both lock the same
    byte do not behave like two processes: whether the second waits, fails, or
    is let in is the platform's business, and a job must not depend on it. One
    lock per state root in this process as well means two threads here contend
    on every platform, the second one waits and says so, and neither can write
    into the other's state whatever the operating system's lock does.
    """

    key = _real(path)
    with THREAD_LOCKS_GUARD:
        found = THREAD_LOCKS.get(key)
        if found is None:
            found = THREAD_LOCKS[key] = threading.Lock()
        return found


def _lock_file(handle) -> str:
    """Take the file lock, and say which mechanism took it.

    The name comes back from here rather than from a platform test somewhere
    else, because this is the only place that knows what actually ran: a caller
    that reads `os.name` reports what the platform would do, not what happened.
    """

    if os.name == "nt":                       # pragma: no cover - Windows only
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return "msvcrt.locking"
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return "flock"


def _unlock_file(handle) -> None:
    try:
        if os.name == "nt":                   # pragma: no cover - Windows only
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass

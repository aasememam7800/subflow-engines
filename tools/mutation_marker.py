"""The record a mutation run leaves behind, so an interrupted one can be undone.

`tools/mutation_check.py` changes a file, runs a test, and puts the file back in a
`finally` - which does not run when the process is killed. A table run that hits a timeout
therefore leaves a mutated file in the tree, and `git add` carries it into a commit that the
packer then trusts, because a committed mutation is a clean tree.

So the harness writes what it changed to a marker file **outside** the package - a marker
inside the tree would ship in the next archive - and both the harness and the packer resolve
it before doing anything else.

Two texts are recorded, not one: the original and what the mutation wrote. A restore that
only knew the original would write it over any change made since, including a person's fix.
So a file is put back only while it still holds exactly what the mutation wrote; anything
else is left alone and named, because that is a human decision.
"""

from __future__ import annotations

import json
import os
import pathlib
import tempfile
import threading

MARKER = pathlib.Path(tempfile.gettempdir()) / "engine-link-mutation-in-progress.json"
LOCK = pathlib.Path(tempfile.gettempdir()) / "engine-link-mutation-check.lock"


def _lock_fd(fd: int) -> str:
    """Ask the operating system for the exclusive lock on `fd`, or raise OSError.

    The same two mechanisms `engine_link/state.py` uses for the engine state, and for the
    same reason: this is the kernel's advisory lock on the open file, not a flag in the
    file's bytes and not a pid inside it. `msvcrt.locking` is `LockFile` underneath and
    locks one byte from the current position, which is why the position is set first;
    `flock` takes the whole file. Both exclude another process immediately, and both are
    released when the handle closes, including when the process is killed.
    """

    if os.name == "nt":                       # pragma: no cover - Windows only
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return "msvcrt.locking"
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return "flock"


def _unlock_fd(fd: int) -> None:
    try:
        if os.name == "nt":                   # pragma: no cover - Windows only
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


HELD: dict = {"fd": None, "mechanism": None}
HELD_GUARD = threading.Lock()
LAST_REFUSAL: dict = {"why": None}


def refusal() -> str:
    """Why the last `take_lock()` said no, in words a person can act on.

    Two different things make it say no and only one of them is a run. The lock file can
    also be unopenable: a temporary directory that cannot be written, or a file another
    user owns. Reporting the second as the first sends a person to wait for a run that does
    not exist, so the reason is kept rather than assumed.
    """

    return LAST_REFUSAL["why"] or "another mutation run holds the lock"


def _read_through(fd: int) -> str:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = []
    while True:
        block = os.read(fd, 4096)
        if not block:
            break
        chunks.append(block)
    return b"".join(chunks).decode("ascii", "replace").strip()


def _write_through(fd: int, text: str) -> None:
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, text.encode("ascii"))


def read_note() -> str:
    """The note in the lock file, read through the handle that holds the lock.

    Windows byte-range locks are mandatory and enforced per handle: while this process
    holds `msvcrt.locking` on byte 0, a second open of the same file cannot touch that
    byte - the read raises `ERROR_LOCK_VIOLATION`. So the note is read through the
    locking descriptor when there is one, and through a plain open only when this process
    holds no lock. Reading it the other way is a test that can only pass on POSIX.
    """

    fd = HELD["fd"]
    if fd is not None:
        try:
            return _read_through(fd)
        except OSError:
            return ""
    try:
        return LOCK.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_note(text: str) -> None:
    """Replace the note, through the locking descriptor when this process holds the lock.

    The same rule as `read_note`, and it is not a convenience: a write through a second
    handle reaches a locked byte as surely as a read does.
    """

    fd = HELD["fd"]
    if fd is not None:
        try:
            _write_through(fd, text)
        except OSError:
            return
        return
    try:
        LOCK.write_text(text, encoding="utf-8")
    except OSError:
        pass


def take_lock() -> bool:
    """Take the run lock, or say that another run holds it.

    One marker name is one run at a time: a second run's startup restore would undo the
    first run's in-flight mutation and turn a caught entry into a silent NOT CAUGHT.

    The exclusion is the operating system's (`_lock_fd`), not the file's existence and not
    a pid written inside it. The earlier version created the file with O_EXCL and then
    decided, from the pid in it, whether the holder was still alive, with `os.kill(pid, 0)`
    as the question. On Windows that call is not a question: `signal.CTRL_C_EVENT` is 0, so
    `os.kill(pid, 0)` is the console-event path and asks the system to interrupt the process
    group named by that number, and every other signal value is `TerminateProcess`. Either
    way the number is trusted as a target, so a stale file whose pid had been reused pointed
    it at whatever process now held that number. For a pid the platform does not have, the
    call raises, the liveness check answered "dead", and the second run took the lock - which
    is the failure the CI run on windows-latest surfaced.

    Nothing here is a heuristic now. A run that is killed leaves the file behind with its
    pid in it, and the kernel has already dropped its lock, so the next run takes it
    immediately. The pid is a note for a reader, and no branch reads it.

    Taking the lock twice in one process is the same lock rather than a second one, and it
    returns True: a holder that cannot re-enter its own lock deadlocks the first caller
    that tries. One release frees it, which is what the harness does.
    """

    with HELD_GUARD:
        if HELD["fd"] is not None:
            return True
        try:
            fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as exc:
            LAST_REFUSAL["why"] = f"the lock file {LOCK} cannot be opened: {exc}"
            return False
        try:
            mechanism = _lock_fd(fd)
        except OSError as exc:
            os.close(fd)
            LAST_REFUSAL["why"] = (f"another mutation run holds the lock, and the "
                                   f"operating system refused it: {exc}")
            return False
        try:
            _write_through(fd, str(os.getpid()))
        except OSError:
            pass
        LAST_REFUSAL["why"] = None
        HELD["fd"] = fd
        HELD["mechanism"] = mechanism
        return True


def release_lock() -> None:
    """Give the lock back. The file stays: unlinking it is how two runs come to hold it.

    A name removed while another process is opening it leaves that process holding a lock
    on a file nobody can see, and the next process creates a fresh one and takes it too.
    The content is a note, so it is cleared rather than deleted with the name.
    """

    with HELD_GUARD:
        fd = HELD["fd"]
        if fd is None:
            return
        HELD["fd"] = None
        HELD["mechanism"] = None
        try:
            os.ftruncate(fd, 0)
        except OSError:
            pass
        _unlock_fd(fd)
        try:
            os.close(fd)
        except OSError:
            pass


def record(originals: dict, mutated: dict | None = None) -> None:
    """Record the originals BEFORE the mutation is written, and the mutation after it.

    The order is the whole point. Recording after the write leaves a window in which the
    file is mutated and nothing says so - which is the window a kill lands in. Called
    again with `mutated` once the writes are done, the record then carries both texts and
    a restore can tell its own mutation from a change somebody made later.
    """

    MARKER.write_text(json.dumps({
        str(path): {"original": original,
                    "mutated": (mutated or {}).get(str(path))}
        for path, original in originals.items()}), encoding="utf-8")


def remember(changed: dict) -> None:
    """Record originals and the text each file holds now, in one step."""

    record(changed, {str(path): pathlib.Path(path).read_text() for path in changed})


def forget() -> None:
    MARKER.unlink(missing_ok=True)


def restore() -> tuple[list[str], list[tuple[str, str]]]:
    """Undo what an interrupted run left, and name what it would not touch.

    Returns (restored, left_alone) where each left_alone entry is (path, why). Files that
    already hold their original text are not written at all.

    The marker is forgotten only when nothing was left alone. A refusal that deleted the
    record would be the worst of both: the packer stops the archive and then destroys the
    only description of the tree it stopped for, so the next pack sees a clean tree with no
    marker and ships the mutated file. Kept, it clears itself as soon as every file matches
    its original again - which is the state a person reaches by putting the tree back - and
    a person who resolves the tree some other way can delete the marker by hand.
    """

    if not MARKER.exists():
        return [], []
    try:
        recorded = json.loads(MARKER.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        forget()
        return [], []
    restored: list[str] = []
    left_alone: list[tuple[str, str]] = []
    for path, record in recorded.items():
        target = pathlib.Path(path)
        if not target.exists():
            left_alone.append((path, "the file is gone"))
            continue
        current = target.read_text(encoding="utf-8")
        if current == record.get("original"):
            continue                                  # already correct: write nothing
        written = record.get("mutated")
        if written is None:
            # The run died between recording the original and writing the mutation: the
            # file is either untouched or somebody else's change, and neither is ours.
            left_alone.append((path, "it changed after the record and before the mutation"))
        elif current == written:
            target.write_text(record["original"], encoding="utf-8")
            restored.append(path)
        else:
            left_alone.append((path, "it has changed since the mutation was written"))
    if not left_alone:
        forget()
    return restored, left_alone

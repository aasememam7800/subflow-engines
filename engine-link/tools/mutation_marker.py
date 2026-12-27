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

MARKER = pathlib.Path(tempfile.gettempdir()) / "engine-link-mutation-in-progress.json"
LOCK = pathlib.Path(tempfile.gettempdir()) / "engine-link-mutation-check.lock"


def _alive(holder: str) -> bool:
    """Whether the pid in a lock file is a process that still exists.

    A `PermissionError` means the process exists and is not ours to signal, which is alive -
    treating it as dead would hand the lock to a second run while the first is mutating.
    """

    if not holder.isdigit():
        return False
    try:
        os.kill(int(holder), 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def take_lock() -> bool:
    """Take the run lock, or say that another run holds it.

    One marker name is one run at a time: a second run's startup restore would undo the
    first run's in-flight mutation and turn a caught entry into a silent NOT CAUGHT. The
    lock is created with O_EXCL, so two runs that both see no lock cannot both create one -
    deciding on `exists()` and then writing is the race this closes.

    A lock whose pid is gone is taken over, so a killed run does not block the next one for
    ever. That branch is the one that matters after a kill, and it has its own test and its
    own mutation entry.
    """

    for _attempt in (1, 2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                holder = LOCK.read_text(encoding="utf-8").strip()
            except OSError:
                holder = ""
            if holder == str(os.getpid()):
                return True
            if _alive(holder):
                return False
            LOCK.unlink(missing_ok=True)
            continue
        except OSError:
            return False
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        finally:
            os.close(fd)
        return True
    return False


def release_lock() -> None:
    try:
        if LOCK.exists() and LOCK.read_text(encoding="utf-8").strip() == str(os.getpid()):
            LOCK.unlink()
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
    forget()
    return restored, left_alone

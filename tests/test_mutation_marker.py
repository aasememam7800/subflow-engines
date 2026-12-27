"""The mutation marker: undo what a killed run left, and never undo a person's fix.

Four cases, because a restore with one case is a restore that has only been seen to work in
the state its author had in mind:

  * the file still holds what the mutation wrote: put the original back;
  * the file already holds the original: write nothing at all;
  * the file holds something else: leave it, and say so - that is a human's change;
  * the packer refuses while an unresolved marker is still there.

The fourth is the one that matters: a committed mutation is a clean tree, so the packer's
dirty-tree refusal cannot see it, and the packer is what puts bytes in an archive.

The lock and the marker are two files in the system temporary directory, and a table run
holds its lock on the first of them. Every test here that creates, holds or deletes either
one uses a copy of its own, in a directory of its own, for this process and for the children
it starts: a test that deleted the production file would leave a table run's lock on an
unlinked inode, and a test that took it would refuse a table the lock it needs.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import mutation_marker  # noqa: E402

TOOLS = str(ROOT / "tools")
# The children take the lock path as an argument, so a test's own lock is the one they
# contend for. A child that imported the module and used the production path would measure
# a different lock from the one under test.
CHILD_PREAMBLE = (
    "import sys, pathlib; sys.path.insert(0, %r); import mutation_marker; "
    "mutation_marker.LOCK = pathlib.Path(sys.argv[1]); " % TOOLS)
ASK_CHILD = CHILD_PREAMBLE + (
    "print('LOCKED' if mutation_marker.take_lock() else 'REFUSED', flush=True)")
HOLD_CHILD = CHILD_PREAMBLE + (
    "ok = mutation_marker.take_lock(); print('LOCKED' if ok else 'REFUSED', flush=True); "
    "import time; time.sleep(60 if ok else 0)")


def _child(program: str, lock) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", program, str(lock)], cwd=str(ROOT),
                          capture_output=True, text=True, timeout=120)


@pytest.fixture
def private_run(tmp_path, monkeypatch):
    """A lock and a marker of this test's own, for this process and for its children.

    The production files live in the system temporary directory, and a table run holds its
    lock on the first of them. A test that used them would contend with the table, or delete
    a file the table's lock depends on - which leaves that lock on an unlinked inode and
    takes the table's exclusion away for the rest of the run. The children find both files
    through `tempfile.gettempdir()`, so pointing that at a directory of this test's own gives
    them copies of their own, and the production code learns no bypass.
    """

    lock = tmp_path / "engine-link-mutation-check.lock"
    marker = tmp_path / "engine-link-mutation-in-progress.json"
    mutation_marker.release_lock()
    monkeypatch.setattr(mutation_marker, "LOCK", lock)
    monkeypatch.setattr(mutation_marker, "MARKER", marker)
    env = dict(os.environ, TMPDIR=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path))
    try:
        yield lock, env
    finally:
        mutation_marker.release_lock()


def _marker(entries: dict) -> None:
    mutation_marker.MARKER.write_text(json.dumps(entries), encoding="utf-8")


def _pack(args, env) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "tools" / "pack.py"), *args],
                          cwd=str(ROOT), capture_output=True, text=True, env=env)


def test_a_file_holding_the_mutation_is_put_back(tmp_path, private_run):
    target = tmp_path / "module.py"
    target.write_text("elif False:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    restored, left = mutation_marker.restore()

    assert restored == [str(target)], restored
    assert not left, left
    assert target.read_text(encoding="utf-8") == "elif any(row):\n"
    assert not mutation_marker.MARKER.exists()


def test_a_file_already_holding_the_original_is_not_written(tmp_path, private_run):
    target = tmp_path / "module.py"
    target.write_text("elif any(row):\n", encoding="utf-8")
    before = os.stat(target).st_mtime_ns
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    restored, left = mutation_marker.restore()

    assert restored == [], restored
    assert not left, left
    assert os.stat(target).st_mtime_ns == before, "the file was written to for nothing"
    assert not mutation_marker.MARKER.exists()


def test_a_file_changed_since_is_left_alone_and_named(tmp_path, private_run):
    target = tmp_path / "module.py"
    target.write_text("elif a_persons_fix:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    restored, left = mutation_marker.restore()

    assert restored == [], restored
    assert left and left[0][0] == str(target), left
    assert "changed since" in left[0][1], left
    assert target.read_text(encoding="utf-8") == "elif a_persons_fix:\n", (
        "a restore undid a change it did not make")
    assert mutation_marker.MARKER.exists(), (
        "the marker was forgotten while it still described a changed file")


def test_the_packer_refuses_while_an_unresolved_marker_exists(tmp_path, private_run):
    _, env = private_run
    target = tmp_path / "module.py"
    target.write_text("elif a_persons_fix:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    run = _pack(["--out", str(tmp_path / "never.tar.gz"), "--local-only"], env)

    assert run.returncode != 0, run.stdout
    assert "interrupted mutation run" in (run.stdout + run.stderr), run.stdout
    assert not (tmp_path / "never.tar.gz").exists(), "it packed anyway"
    assert mutation_marker.MARKER.exists(), "the refusal destroyed the marker it refused for"


def test_the_packer_refuses_while_a_mutation_run_holds_the_lock(tmp_path, private_run):
    """A pack that runs while a table is mid-entry can carry bytes that are in no commit.

    The marker alone cannot close this: it is resolved before the dirty-tree check, so a
    mutation that starts after that check lands inside the copy loop, and the archive then
    verifies against an inventory computed over the staged files while PROVENANCE says the
    tree was clean. The packer therefore takes the same lock the harness holds, for its
    whole run, and refuses when it cannot.
    """

    lock, env = private_run
    holder = subprocess.Popen([sys.executable, "-c", HOLD_CHILD, str(lock)], cwd=str(ROOT),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        line = holder.stdout.readline().strip()
        assert line == "LOCKED", "the holder did not take the lock: %r" % line
        run = _pack(["--out", str(tmp_path / "never.tar.gz"), "--local-only"], env)
        assert run.returncode != 0, run.stdout
        assert "mutation run holds the lock" in (run.stdout + run.stderr), run.stdout
        assert not (tmp_path / "never.tar.gz").exists(), "it packed anyway"
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=60)


def test_a_refused_marker_is_kept_and_clears_once_the_tree_matches(tmp_path, private_run):
    """A refusal must not destroy the record it refused for.

    A pack that refuses and forgets is the worst of both: it stops the archive and then
    deletes the only description of the tree it stopped for, so the next pack sees a clean
    tree with no marker and ships the mutated file. The marker survives the refusal and goes
    away by itself once every file holds its original again.
    """

    _, env = private_run
    target = tmp_path / "module.py"
    target.write_text("elif a_persons_fix:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    run = _pack(["--out", str(tmp_path / "never.tar.gz"), "--local-only"], env)
    assert run.returncode != 0, run.stdout
    assert mutation_marker.MARKER.exists(), \
        "the refusal deleted the record of what it refused for"
    assert target.read_text(encoding="utf-8") == "elif a_persons_fix:\n"

    # The person puts the tree back, which is the state the marker describes.
    target.write_text("elif any(row):\n", encoding="utf-8")
    restored, left = mutation_marker.restore()
    assert not restored and not left, (restored, left)
    assert not mutation_marker.MARKER.exists(), "the resolved marker was kept"


def test_the_packer_resolves_a_marker_it_can(tmp_path, private_run):
    """A marker the packer can resolve is resolved and named, not left for the next run."""

    target = tmp_path / "module.py"
    target.write_text("elif False:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})
    import pack

    pack.resolve_interrupted_mutations()

    assert target.read_text(encoding="utf-8") == "elif any(row):\n"
    assert not mutation_marker.MARKER.exists()


def test_the_record_lands_before_the_mutation(monkeypatch, tmp_path, private_run):
    """The order is the fix: a record written after the mutation leaves a window.

    Driven through the harness itself with one entry pointed at a file in a temporary
    directory, so what is measured is the real call order rather than a reading of it.
    """

    import mutation_check

    target = tmp_path / "probe.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    seen = []
    real = mutation_marker.record

    def spy(originals, mutated=None):
        seen.append({str(p): pathlib.Path(p).read_text() for p in originals})
        return real(originals, mutated)

    monkeypatch.setattr(mutation_marker, "record", spy)
    monkeypatch.setattr(mutation_check, "_record", spy)
    # A selector from another file: pointing the harness at this file would run this test
    # inside it, which runs the harness again, which runs this test - the recursion that
    # caught this line the first time it was written.
    mutation_check._run_one(
        "probe", str(target), "VALUE = 1", "VALUE = 2",
        "tests/test_router.py::test_one_engine_that_can_do_the_job_says_it_is_the_only_one")

    assert seen, "the harness never recorded anything"
    assert seen[0][str(target)] == "VALUE = 1\n", (
        "the record was written after the mutation: the file already held %r"
        % seen[0][str(target)])
    assert target.read_text(encoding="utf-8") == "VALUE = 1\n", "the mutation was not undone"


def test_a_record_with_no_mutated_text_is_left_alone(tmp_path, private_run):
    """A run killed between the record and the write describes a file it never changed."""

    target = tmp_path / "module.py"
    target.write_text("something a person wrote\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": None}})

    restored, left = mutation_marker.restore()

    assert restored == [], restored
    assert left and "before the mutation" in left[0][1], left
    assert target.read_text(encoding="utf-8") == "something a person wrote\n"
    assert mutation_marker.MARKER.exists(), (
        "the marker was forgotten while it still described an unexplained file")


def test_a_lock_left_by_a_dead_run_is_taken_over(private_run):
    """A killed run leaves a file with a pid in it and no lock: the next run takes it.

    Measured with a pid no process has, which is what a killed run leaves behind. Nothing
    reads that pid: the kernel released the lock when the process ended, so this is a
    consequence of the mechanism rather than a branch inside it. It is still tested, because
    the consequence is what a person needs after a kill.
    """

    mutation_marker.write_note("999999")          # what a killed run leaves behind
    assert mutation_marker.read_note() == "999999", "the note was never written"
    assert mutation_marker.take_lock(), "a dead run's lock blocked the next table"
    assert mutation_marker.read_note() == str(os.getpid())


def test_a_second_process_cannot_take_the_lock(private_run):
    """One table at a time, measured with a process rather than with a file.

    This replaces a test that wrote a live-looking pid into the lock file and asserted the
    next `take_lock()` refused. That measured the pid branch, and the pid branch is what was
    wrong: on Windows the pid the test wrote belongs to no process, the liveness check
    raised, and the second run took the lock. A test that can only pass where the lock
    happens to work is not a test of the lock, so this one holds the lock here and asks a
    real second process whether it can take it.
    """

    lock, _ = private_run
    assert mutation_marker.take_lock(), "the first run could not take the lock"
    child = _child(ASK_CHILD, lock)
    assert child.returncode == 0, child.stderr
    assert "REFUSED" in child.stdout, (
        "a second process took the lock: %s%s" % (child.stdout, child.stderr))
    assert mutation_marker.read_note() == str(os.getpid()), \
        "the refused child wrote over the holder's note"


def test_the_lock_excludes_even_when_the_note_names_a_dead_pid(private_run):
    """The CI failure, reproduced on any platform: the note is not the lock.

    On windows-latest this shape let a second run in - the file held a pid no process has,
    the liveness check answered "dead", and the second run took the lock. Here the holder is
    alive and keeps its lock while the note is overwritten with a pid that does not exist,
    and a second process must still be refused. Run against the pid-based lock this fails on
    Linux too, which is what makes it a test of the lock rather than of Windows.
    """

    lock, _ = private_run
    assert mutation_marker.take_lock(), "the first run could not take the lock"
    mutation_marker.write_note("999999")          # a pid no process has, while we hold it
    assert mutation_marker.read_note() == "999999", (
        "the note did not change, so the refusal below would prove nothing about the lock")
    child = _child(ASK_CHILD, lock)
    assert child.returncode == 0, child.stderr
    assert "REFUSED" in child.stdout, (
        "a stale pid in the note handed the lock to a second process: %s%s"
        % (child.stdout, child.stderr))


def test_the_holder_can_take_its_own_lock_again_and_one_release_frees_it(private_run):
    """Re-entry is the same lock, and a release has to be a release.

    A holder that cannot re-enter its own lock deadlocks the first caller that tries, so the
    second acquire from the holding process succeeds. The other half matters as much: after
    one release another process must be able to take it, which is what a lock that merely
    looks taken gets wrong.
    """

    lock, _ = private_run
    assert mutation_marker.take_lock(), "the first acquire failed"
    assert mutation_marker.take_lock(), "the holder could not re-enter its own lock"
    mutation_marker.release_lock()
    child = _child(ASK_CHILD, lock)
    assert "LOCKED" in child.stdout, (
        "one release did not free the lock: %s%s" % (child.stdout, child.stderr))
    assert mutation_marker.take_lock(), "the lock was not free after the child exited"


def test_a_lock_held_by_a_process_that_is_killed_is_free_again(private_run):
    """The property a pid file cannot have: the kernel releases what the process held.

    A run killed without a `finally` leaves the lock file behind with its pid in it. The next
    run has to take the lock: not wait for a pid that no longer exists, and not terminate
    anything to find out whether it does.
    """

    lock, _ = private_run
    child = subprocess.Popen([sys.executable, "-c", HOLD_CHILD, str(lock)], cwd=str(ROOT),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        line = child.stdout.readline().strip()
        assert line == "LOCKED", "the holding child did not take the lock: %r" % line
        assert not mutation_marker.take_lock(), "the lock did not exclude a live holder"
        child.kill()
        child.wait(timeout=60)
        assert mutation_marker.take_lock(), "a killed holder's lock was not released"
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=60)


def test_a_lock_that_cannot_be_opened_says_so_rather_than_blaming_a_run(tmp_path,
                                                                      monkeypatch):
    """Fail-closed is not enough when it misdiagnoses itself.

    A temporary directory that cannot be written, or a lock file another user owns, is not
    another run: nothing is running. The refusal has to say which it is, because the wrong
    one sends a person to wait for a run that does not exist.
    """

    blocker = tmp_path / "not-a-lock"
    blocker.mkdir()
    mutation_marker.release_lock()
    monkeypatch.setattr(mutation_marker, "LOCK", blocker)

    assert not mutation_marker.take_lock(), "a directory was taken as a lock file"
    why = mutation_marker.refusal()
    assert "cannot be opened" in why, why
    assert "another mutation run" not in why, why

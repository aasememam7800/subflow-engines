"""The mutation marker: undo what a killed run left, and never undo a person's fix.

Four cases, because a restore with one case is a restore that has only been seen to work in
the state its author had in mind:

  * the file still holds what the mutation wrote: put the original back;
  * the file already holds the original: write nothing at all;
  * the file holds something else: leave it, and say so - that is a human's change;
  * the packer refuses while an unresolved marker is still there.

The fourth is the one that matters: a committed mutation is a clean tree, so the packer's
dirty-tree refusal cannot see it, and the packer is what puts bytes in an archive.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import mutation_marker  # noqa: E402


def _marker(entries: dict) -> None:
    mutation_marker.MARKER.write_text(json.dumps(entries), encoding="utf-8")


def test_a_file_holding_the_mutation_is_put_back(tmp_path):
    target = tmp_path / "module.py"
    target.write_text("elif False:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    restored, left = mutation_marker.restore()

    assert restored == [str(target)], restored
    assert not left, left
    assert target.read_text(encoding="utf-8") == "elif any(row):\n"
    assert not mutation_marker.MARKER.exists()


def test_a_file_already_holding_the_original_is_not_written(tmp_path):
    target = tmp_path / "module.py"
    target.write_text("elif any(row):\n", encoding="utf-8")
    before = os.stat(target).st_mtime_ns
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    restored, left = mutation_marker.restore()

    assert restored == [], restored
    assert not left, left
    assert os.stat(target).st_mtime_ns == before, "the file was written to for nothing"
    assert not mutation_marker.MARKER.exists()


def test_a_file_changed_since_is_left_alone_and_named(tmp_path):
    target = tmp_path / "module.py"
    target.write_text("elif a_persons_fix:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})

    restored, left = mutation_marker.restore()

    assert restored == [], restored
    assert left and left[0][0] == str(target), left
    assert "changed since" in left[0][1], left
    assert target.read_text(encoding="utf-8") == "elif a_persons_fix:\n", (
        "a restore undid a change it did not make")


def test_the_packer_refuses_while_an_unresolved_marker_exists(tmp_path):
    target = tmp_path / "module.py"
    target.write_text("elif a_persons_fix:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})
    try:
        run = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "pack.py"), "--out",
             str(tmp_path / "never.tar.gz"), "--local-only"],
            cwd=str(ROOT), capture_output=True, text=True)
        assert run.returncode != 0, run.stdout
        assert "interrupted mutation run" in (run.stdout + run.stderr), run.stdout
        assert not (tmp_path / "never.tar.gz").exists(), "it packed anyway"
    finally:
        mutation_marker.forget()


def test_the_packer_resolves_a_marker_it_can(tmp_path):
    """A marker the packer can resolve is resolved and named, not left for the next run."""

    target = tmp_path / "module.py"
    target.write_text("elif False:\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": "elif False:\n"}})
    sys.path.insert(0, str(ROOT / "tools"))
    import pack

    pack.resolve_interrupted_mutations()

    assert target.read_text(encoding="utf-8") == "elif any(row):\n"
    assert not mutation_marker.MARKER.exists()


def test_the_record_lands_before_the_mutation(monkeypatch, tmp_path):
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


def test_a_record_with_no_mutated_text_is_left_alone(tmp_path):
    """A run killed between the record and the write describes a file it never changed."""

    target = tmp_path / "module.py"
    target.write_text("something a person wrote\n", encoding="utf-8")
    _marker({str(target): {"original": "elif any(row):\n", "mutated": None}})

    restored, left = mutation_marker.restore()

    assert restored == [], restored
    assert left and "before the mutation" in left[0][1], left
    assert target.read_text(encoding="utf-8") == "something a person wrote\n"


def test_a_lock_left_by_a_dead_run_is_taken_over():
    """The branch that matters after a kill: a dead pid must not block the next table.

    Measured with a pid no process has. Without this branch a killed run would block every
    later table for ever, which is worse than the mutation it was guarding against.
    """

    mutation_marker.LOCK.unlink(missing_ok=True)
    mutation_marker.LOCK.write_text("999999", encoding="utf-8")
    try:
        assert mutation_marker.take_lock(), "a dead run's lock blocked the next table"
        assert mutation_marker.LOCK.read_text(encoding="utf-8").strip() == str(os.getpid())
    finally:
        mutation_marker.LOCK.unlink(missing_ok=True)
        mutation_marker.release_lock()


def test_a_second_run_cannot_take_the_lock():
    """One table at a time: a second run's restore would undo the first run's mutation."""

    mutation_marker.LOCK.unlink(missing_ok=True)
    assert mutation_marker.take_lock(), "the first run could not take the lock"
    try:
        mutation_marker.LOCK.write_text("1", encoding="utf-8")      # a live holder: pid 1
        assert not mutation_marker.take_lock(), "a second run took the lock anyway"
    finally:
        mutation_marker.LOCK.unlink(missing_ok=True)
        mutation_marker.release_lock()

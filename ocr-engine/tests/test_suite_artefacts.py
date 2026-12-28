"""Where a suite run puts what it writes.

From r69 the suite ships inside the package, so anything a run leaves behind lands in
the archive a reader holds. The code union is ours and moved out of the tree; pytest's
own __pycache__ and .pytest_cache are not, and ENGINE-NOTES records that they are
expected when the shipped suite is run in place.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests import conftest


def test_the_union_is_written_outside_the_tree(tmp_path):
    """The cross-session union must not grow a .cache inside the package.

    Mutation: point CODES_FILE back at ROOT/.cache and this fails on the first
    assertion - which is the behaviour the archive shipped until r69."""
    root = Path(__file__).resolve().parent.parent
    assert root not in conftest.CODES_FILE.parents, conftest.CODES_FILE

    stale = root / ".cache" / "codes_seen.json"
    before = stale.stat().st_mtime_ns if stale.exists() else None
    target = tmp_path / "union.json"
    env = dict(os.environ, OCR_CODES_SEEN=str(target), PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-m", "pytest", "tests/test_machine_faults.py", "-q",
                           "-p", "no:cacheprovider"], cwd=root, capture_output=True,
                          text=True, env=env, timeout=300)
    assert proc.returncode == 0, proc.stdout[-1500:]
    assert target.is_file(), proc.stdout[-800:]
    seen = json.loads(target.read_text(encoding="utf-8"))
    assert isinstance(seen, list) and seen, seen
    after = stale.stat().st_mtime_ns if stale.exists() else None
    assert after == before, "the run wrote a union into the tree it was run in"


def test_a_run_leaves_no_new_file_in_the_tree(tmp_path):
    """The video fixture drew into ROOT/.cache: 101 files per run, inside the package.

    From r69 the suite ships inside the package, so a fixture that renders into the tree
    leaves its frames and its mp4 in the archive a reader holds - issue #3. The fixture
    builds into a run-owned directory now, and this is the assertion that says so: the
    same run that used to leave 101 files leaves none. pytest's own __pycache__ and
    .pytest_cache are excluded because ENGINE-NOTES records them as expected when the
    shipped suite is run in place; everything else in the tree must come back unchanged.

    It runs every file that requests that fixture - test_cli, test_run and
    test_machine_faults - because those three are the set that can leak: a row that ran
    one of them would stay green while the other two drew into the package. That set is
    the claim, so it is named here rather than left to a list somewhere else.

    It costs about 53 s inside the suite (test_run.py is the expensive one, with two video
    reads; the other two are seconds). The cost is stated because a slow row with no
    explanation gets trimmed later by someone who reads the number and not the reason.

    Mutation: point video_en back at ROOT/.cache and this reports the files it left."""
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parent.parent

    def listing() -> list:
        return sorted(item.relative_to(root).as_posix() for item in root.rglob("*")
                      if item.is_file()
                      and not ({"__pycache__", ".pytest_cache"} & set(item.relative_to(root).parts))
                      and item.suffix != ".pyc")

    before = listing()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               OCR_CODES_SEEN=str(tmp_path / "union.json"))
    # Every file that uses the leaking fixture, not the one where the leak happened to be
    # noticed: video_en is requested by test_cli, test_run and test_machine_faults, and a
    # row that ran one of them would stay green while the other two drew into the package.
    # test_run.py is the expensive one here (~70-80 s in this subprocess, two video reads);
    # the other two are seconds. The claim in this row is only as wide as the risk.
    users = ["tests/test_cli.py", "tests/test_run.py", "tests/test_machine_faults.py"]
    proc = subprocess.run([sys.executable, "-m", "pytest", *users, "-q",
                           "-p", "no:cacheprovider"], cwd=root, capture_output=True,
                          text=True, env=env, timeout=600)
    assert proc.returncode == 0, proc.stdout[-1500:]
    after = listing()
    new = [item for item in after if item not in before]
    assert not new, f"the run left {len(new)} new file(s) in the tree: {new[:10]}"

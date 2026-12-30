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

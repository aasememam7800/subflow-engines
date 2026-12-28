"""Run the shipped archive's own suite inside an extraction of it, and record what happened.

    python3 tools/prove_suite.py dist/ocr-engine-1.0.0-shipped.tar.gz

Writes SUITE-ON-ARCHIVE.json beside PROOF.md at the tree root - NOT under reports/.
reports/ ships, and a file that records the archive's digest cannot sit inside the archive
whose digest it records: adding it would change the digest it names, and a report left in
reports/ by an earlier version of this tool shipped exactly that contradiction, describing
a container it was not in. The report carries the archive's sha256 and size, the file count taken BEFORE the
first chunk (the suite writes into the extraction, so a count taken after it describes the run),
the counts, and every skip with its reason; PROOF.md cites it, and it is refused as evidence for a different
archive than the one it names.

Chunks, because a single pytest process over this suite takes longer than the twenty-minute
ceiling that a CI job puts on it: a chunked run gives a complete count where one process
would be killed halfway and report nothing.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHUNK = 10
TIMEOUT = 240


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    if not argv:
        raise SystemExit("usage: tools/prove_suite.py <shipped archive>")
    archive = Path(argv[0]).resolve()
    budget = float(argv[1]) if len(argv) > 1 else 100.0
    digest = _sha256(archive)
    where = Path(tempfile.mkdtemp(prefix="suite-on-archive-"))
    with tarfile.open(archive) as tar:
        tar.extractall(where)

    # Counted BEFORE the first chunk runs. The suite writes into the extraction it is
    # handed - __pycache__, .pytest_cache, the frames a video test renders - so a count
    # taken afterwards describes the run, not the bytes. The previous signed report
    # read 346 against an archive of 323 member entries: a true count of the wrong
    # object, in a report whose subject was the archive. The leavings are excluded by
    # name here as well, so a resumed run cannot inflate the number either.
    LEAVINGS = {"__pycache__", ".pytest_cache"}

    def _extracted_files(root: Path) -> int:
        return sum(1 for item in root.rglob("*")
                   if item.is_file() and item.suffix != ".pyc"
                   and not (set(item.relative_to(root).parts) & LEAVINGS))

    extracted_files = _extracted_files(where)

    # inherit the interpreter's environment: a stripped one loses the venv pytest lives in,
    # and a collector that cannot import its runner reports zero tests rather than an error
    import os
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    ids = [line.strip() for line in subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=where, capture_output=True, text=True, env=env).stdout.splitlines() if "::" in line]
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    skips: list[dict] = []
    chunks = 0
    # the state and the report live beside PROOF.md, NOT under reports/: reports/ ships,
    # and a file recording the archive's own digest cannot be inside the archive whose
    # digest it records - adding it would change the digest it names
    state_path = Path(tempfile.gettempdir()) / "suite_on_archive.state.json"
    start = 0
    if state_path.is_file():
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        if saved.get("archive_sha256") == digest and saved.get("collected") == len(ids):
            start, counts, skips, chunks = saved["start"], saved["counts"], saved["skips"], saved["chunks"]
            print(f"resuming at {start}", flush=True)
    began = time.time()
    while start < len(ids):
        if time.time() - began > budget:
            state_path.write_text(json.dumps({"archive_sha256": digest, "collected": len(ids),
                                              "start": start, "counts": counts, "skips": skips,
                                              "chunks": chunks}), encoding="utf-8")
            print(f"stopping at {start} of {len(ids)} (budget); re-run to continue", flush=True)
            return 0
        chunk = ids[start:start + CHUNK]
        proc = subprocess.run([sys.executable, "-m", "pytest", *chunk, "-q", "-rs",
                               "-p", "no:cacheprovider"], cwd=where, capture_output=True,
                              text=True, timeout=TIMEOUT, env=env)
        chunks += 1
        out = proc.stdout
        tail = out.strip().splitlines()[-1] if out.strip() else ""
        for key, pattern in (("passed", r"(\d+) passed"), ("failed", r"(\d+) failed"),
                             ("skipped", r"(\d+) skipped"), ("errors", r"(\d+) error")):
            found = re.search(pattern, tail)
            counts[key] += int(found.group(1)) if found else 0
        for line in out.splitlines():
            found = re.match(r"SKIPPED \[(\d+)\] ([^:]+):(\d+): (.*)", line)
            if found:
                skips.append({"count": int(found.group(1)),
                              "at": f"{found.group(2)}:{found.group(3)}",
                              "reason": found.group(4)})
        if proc.returncode not in (0, 1):
            raise SystemExit(f"chunk at {start} returned {proc.returncode}:\n{out[-2000:]}")
        print(f"{start + len(chunk)}/{len(ids)} {tail}", flush=True)
        start += len(chunk)

    report = {
        "archive": archive.name,
        "archive_sha256": digest,
        "archive_bytes": archive.stat().st_size,
        "extracted_files": extracted_files,
        "collected": len(ids),
        "chunks": chunks,
        "chunk_size": CHUNK,
        **counts,
        "skips": skips,
        "command": "python3 tools/prove_suite.py " + str(archive),
        "what_this_is": ("the archive's own suite, run inside an extraction of these bytes with "
                         "nothing copied in from a checkout. It is a fact about the archive's "
                         "tests, not about the engine's behaviour on a machine other than this one."),
    }
    if state_path.is_file():
        state_path.unlink()
    target = ROOT / "SUITE-ON-ARCHIVE.json"
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("collected", "passed", "skipped", "failed", "errors")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

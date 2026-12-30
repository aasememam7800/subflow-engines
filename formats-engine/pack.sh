#!/bin/sh
# Build the shipped archive: prove the generated tables match the code, strip
# build output, then prove it is gone.
#
# The check is a hard stop on purpose. A package whose manifest describes
# different code is the one thing a reader cannot check for themselves, and a
# warning in a pack log is a warning nobody reads.
set -e
cd "$(dirname "$0")"
name=${1:-formats-engine-1.3.2-r9.tar.gz}
# Build output goes first: a shipped-file change after the manifest is written
# leaves the manifest describing a tree that no longer exists.
find . -name "__pycache__" -type d -prune -exec rm -rf {} +
find . -name "*.pyc" -delete
rm -rf work
# Shard parts and per-pass run records are build output: they carry the
# measuring machine's paths and are never read at run time.
rm -f data/audit-part-*.json
rm -rf data/runs
# A leftover from an older store layout: nothing reads it, and it carried a
# second, older set of measurements beside the tables.
rm -f data/measurements.json
python3 tools/pack_check.py .
cd ..
# The container is part of the identity now, so it is written to fixed values
# rather than to whatever the machine happens to hold. A plain `tar czf` puts
# every file's mtime and the gzip header's timestamp inside the hash, so two
# packs of one tree came out as two shas and a reader re-cutting the tree could
# not tell a real mismatch from a timestamp. Sorted paths, mtime 0, uid/gid 0,
# no owner names, mode by entry kind, and a gzip header with no timestamp and no
# name: the same content gives the same bytes, which is the treatment
# ocr-engine/tools/make_dist.py already gives its archives.
python3 - "$name" <<'PACK'
import gzip, os, sys, tarfile

name = sys.argv[1]
skip_dirs = {"__pycache__", "work", ".git"}

entries = []
for base, dirs, files in os.walk("formats-engine"):
    dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
    entries.append(base)
    for item in sorted(files):
        if not item.endswith(".pyc"):
            entries.append(os.path.join(base, item))
entries.sort(key=lambda path: path.replace(os.sep, "/"))


def clean(info):
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mode = 0o644 if info.isreg() else 0o755
    return info


out = "/downloads/" + name
with open(out, "wb") as raw:
    with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tar:
            for path in entries:
                tar.add(path, arcname=path.replace(os.sep, "/"), filter=clean,
                        recursive=False)
print("wrote", out)
PACK
echo "wrote /downloads/$name"

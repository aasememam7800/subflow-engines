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
tar czf "/downloads/$name" --exclude="__pycache__" --exclude="*.pyc" --exclude="work" formats-engine
echo "wrote /downloads/$name"

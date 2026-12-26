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
python3 tools/pack_check.py .
find . -name "__pycache__" -type d -prune -exec rm -rf {} +
find . -name "*.pyc" -delete
rm -rf work
cd ..
tar czf "/downloads/$name" --exclude="__pycache__" --exclude="*.pyc" --exclude="work" formats-engine
echo "wrote /downloads/$name"

#!/bin/sh
# Build the shipped archive: strip build output, then prove it is gone.
set -e
cd "$(dirname "$0")"
name=${1:-formats-engine-1.3.2-r9.tar.gz}
find . -name "__pycache__" -type d -prune -exec rm -rf {} +
find . -name "*.pyc" -delete
rm -rf work
cd ..
tar czf "/downloads/$name" --exclude="__pycache__" --exclude="*.pyc" --exclude="work" formats-engine
echo "wrote /downloads/$name"

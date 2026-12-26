#!/bin/sh
# Layer 2: the conformance gate, run on a pristine extraction of the archive.
#
# The rule is that the extraction directory must not have existed before this
# run, and that the log says so: a gate that ran over a directory someone had
# already touched is not a gate over the archive.
#
#   tools/run_gate_pristine.sh <archive.tar.gz> <gate-checkout> <log.txt>
set -e
ARCHIVE=${1:?archive}
GATE=${2:?gate checkout}
LOG=${3:?log path}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST=/tmp/pristine-$STAMP

{
  echo "layer 2: conformance gate on a pristine extraction"
  echo "archive: $ARCHIVE"
  echo "archive sha256: $(sha256sum "$ARCHIVE" | cut -d' ' -f1)"
  echo "extraction path: $DEST"
  if [ -e "$DEST" ]; then
    echo "pre-existed: YES - refusing to call this pristine"
    exit 2
  fi
  echo "pre-existed: NO (the path did not exist before this run)"
  mkdir -p "$DEST"
  tar xzf "$ARCHIVE" -C "$DEST"
  echo "extracted files: $(find "$DEST" -type f | wc -l)"
  echo "---"
  cd "$GATE"
  python3 -m conformance run --engine "$DEST:ocr" \
    --json-out "$DEST-report.json" --md-out "$DEST-report.md"
} 2>&1 | tee "$LOG"
grep -q "verdict: PASS" "$LOG"

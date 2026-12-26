#!/bin/sh
# Measure the build, prove every container, compose the report, run the tests.
set -e
cd "$(dirname "$0")"
python3 -m formats_engine.cli catalog
# Three whole passes, spaced apart, so a row's samples come from different
# machine states rather than from three runs inside one second. The spacing is
# what makes the spread mean something; set AUDIT_SPACING_SECONDS to change it.
mkdir -p data/runs
spacing=${AUDIT_SPACING_SECONDS:-600}
pass=1
while [ "$pass" -le 3 ]; do
  rm -f data/audit-part-*.json
  i=0
  while [ "$i" -lt 8 ]; do
    python3 -m formats_engine.cli audit --shard "$i/8" --out "data/audit-part-$i.json"
    i=$((i + 1))
  done
  python3 -m formats_engine.cli merge-audit data/audit-part-*.json \
      --out "data/runs/pass-$pass.json"
  pass=$((pass + 1))
  if [ "$pass" -le 3 ]; then sleep "$spacing"; fi
done
python3 -m formats_engine.cli merge-runs data/runs/pass-*.json --out data/audit.json
python3 -m formats_engine.cli report
python3 -m formats_engine.cli measurements --out measurements.json
python3 -m formats_engine.cli manifest --out manifest.json
# Build output goes before the suite, the same way pack.sh clears it before it
# packs: the audit leaves work/ behind and the declared-set check refuses a tree
# that carries it, because such a tree is not a package. Without this a full
# measurement run always ends red and the red says nothing about the code.
find . -name "__pycache__" -type d -prune -exec rm -rf {} +
find . -name "*.pyc" -delete
rm -rf work data/runs
rm -f data/audit-part-*.json
python3 -m unittest discover -s tests -v

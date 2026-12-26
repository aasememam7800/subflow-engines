#!/bin/sh
# Measure the build, prove every container, compose the report, run the tests.
set -e
cd "$(dirname "$0")"
python3 -m formats_engine.cli catalog
rm -f data/audit-part-*.json
i=0
while [ "$i" -lt 8 ]; do
  python3 -m formats_engine.cli audit --shard "$i/8" --out "data/audit-part-$i.json"
  i=$((i + 1))
done
python3 -m formats_engine.cli merge-audit data/audit-part-*.json --out data/audit.json
python3 -m formats_engine.cli report
python3 -m formats_engine.cli measurements --out measurements.json
python3 -m formats_engine.cli manifest --out manifest.json
python3 -m unittest discover -s tests -v

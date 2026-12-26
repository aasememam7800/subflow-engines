#!/bin/sh
# Reproduce the report this gate was delivered with.
#
#   ./demo.sh /path/to/tts_engine /path/to/formats-engine
#
# The TTS engine's default provider is a network service, so the run is given a
# job that uses its offline provider; everything else is the gate's own defaults.
set -e
TTS=${1:?path to the tts engine package}
FORMATS=${2:?path to the formats engine package}
HERE=$(cd "$(dirname "$0")" && pwd)
cat > /tmp/gate-tts-job.json <<'JSON'
{"operation": "dub", "options": {"provider": "tone", "format": "wav"}}
JSON
python3 -m conformance run \
  --engine "$TTS:tts" \
  --engine "$FORMATS:formats-engine" \
  --absent "ocr=design only: no code exists yet, so the gate records it absent rather than passing it" \
  --job "tts=/tmp/gate-tts-job.json" \
  --json-out "$HERE/report.json" --md-out "$HERE/report.md"
